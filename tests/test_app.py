import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from backend import app as dashboard


class AppTests(unittest.TestCase):
    def setUp(self):
        deployment = patch.dict(dashboard.SETTINGS, mode="proxy", proxy_header="X-Chaoxing-Proxy-Token")
        deployment.start()
        self.addCleanup(deployment.stop)
        dashboard.app.config["TESTING"] = True
        self.client = dashboard.app.test_client()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        data_dir = patch.object(dashboard, "DATA_DIR", Path(temp.name))
        data_dir.start()
        self.addCleanup(data_dir.stop)
        self.proxy_headers = {"X-Chaoxing-Proxy-Token": "a" * 64}
        token_patch = patch("backend.app.PROXY_TOKEN_FILE")
        self.token_file = token_patch.start()
        self.addCleanup(token_patch.stop)
        self.token_file.read_text.return_value = "a" * 64

    def test_cached_endpoints_are_available(self):
        for path in ("/", "/api/courses", "/api/homework", "/api/exam"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            response.close()

    @patch("backend.app.save_config")
    @patch("backend.app.verify_login", return_value=False)
    def test_invalid_cookie_is_not_saved(self, _verify_login, save_config):
        response = self.client.post(
            "/api/config/cookie",
            json={"cookie": "uid=invalid"},
            headers=self.proxy_headers,
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.get_json()["ok"])
        save_config.assert_not_called()

    def test_refresh_lock_rejects_overlapping_refresh(self):
        dashboard._REFRESH_LOCK.acquire()
        try:
            response = self.client.post("/api/refresh", headers=self.proxy_headers)
        finally:
            dashboard._REFRESH_LOCK.release()

        self.assertEqual(response.status_code, 409)

    @patch("backend.app.verify_login", return_value=True)
    def test_course_login_failure_after_valid_homepage(self, _verify):
        with (
            patch("backend.app.fetch_courses", side_effect=dashboard.LoginRequired),
            patch("backend.app.save_config") as save,
            patch("backend.app._save_cache") as cache,
        ):
            status = self.client.get("/api/auth/status")
            self.assertFalse(status.get_json()["loginValid"])
            for path, code in [("/api/refresh", 401), ("/api/config/cookie", 400)]:
                response = self.client.post(path, json={"cookie": "uid=invalid"}, headers=self.proxy_headers)
                self.assertEqual(response.status_code, code)
                self.assertEqual(response.get_json()["code"], "LOGIN_REQUIRED")
            save.assert_not_called()
            cache.assert_not_called()
            self.assertFalse(dashboard._REFRESH_LOCK.locked())

    @patch("backend.app.verify_login", return_value=True)
    def test_course_data_failures_do_not_replace_cookie_or_cache(self, _verify):
        with (
            patch("backend.app.fetch_courses") as fetch,
            patch("backend.app.save_config") as save,
            patch("backend.app._save_cache") as cache,
            patch("backend.refresh_guard.now", return_value=1_800_000_000) as clock,
        ):
            for result, code in [([], "COURSE_EMPTY"), (TimeoutError("private"), "NETWORK_ERROR")]:
                clock.return_value += 61
                fetch.side_effect = [result, result]
                for path in ["/api/config/cookie", "/api/refresh"]:
                    response = self.client.post(path, json={"cookie": "uid=invalid"}, headers=self.proxy_headers)
                    self.assertEqual(response.status_code, 502)
                    self.assertEqual(response.get_json()["code"], code)
                    self.assertNotIn("private", response.get_json()["error"])
            save.assert_not_called()
            cache.assert_not_called()

    @patch("backend.app.verify_login", return_value=True)
    def test_login_expires_during_refresh(self, _verify):
        dashboard._save_course_scope({"1:2": dict(courseId="1", classId="2", listed=True, included=True)})
        with (
            patch("backend.app.fetch_courses", return_value=[{"courseId": "1", "classId": "2"}]) as fetch,
            patch("backend.app.fetch_course_encs", return_value={"exam": "abc", "work": ""}),
            patch("backend.app.fetch_exam", side_effect=dashboard.LoginRequired),
            patch("backend.app._save_cache") as save,
        ):
            response = self.client.post("/api/refresh", headers=self.proxy_headers)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.get_json()["code"], "LOGIN_REQUIRED")
            fetch.assert_called_once()
            save.assert_not_called()

    def test_cross_site_post_is_rejected(self):
        response = self.client.post(
            "/api/refresh",
            headers={**self.proxy_headers, "Origin": "https://attacker.example"},
        )

        self.assertEqual(response.status_code, 403)

    def test_proxy_auth_is_required_for_writes(self):
        for path in ("/api/config/cookie", "/api/refresh"):
            for headers in ({}, {"X-Chaoxing-Proxy-Token": "b" * 64}):
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(self.client.post(path, headers=headers).status_code, 403)

        self.token_file.read_text.side_effect = FileNotFoundError
        self.assertEqual(
            self.client.post("/api/config/cookie", headers=self.proxy_headers).status_code, 403
        )

    def test_https_origin_through_local_proxy(self):
        response = self.client.post(
            "/api/config/cookie",
            base_url="http://dashboard.example",
            headers={
                **self.proxy_headers,
                "Origin": "https://dashboard.example",
                "Sec-Fetch-Site": "same-origin",
                "X-Forwarded-Proto": "https",
            },
        )
        self.assertEqual(response.status_code, 400)  # Handler rejects an empty Cookie.

    def test_api_disables_caching_and_adds_security_headers(self):
        response = self.client.get("/api/meta")

        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_course_merge_replaces_only_matching_course(self):
        old = [
            {"courseId": "1", "classId": "a", "title": "old"},
            {"courseId": "2", "classId": "b", "title": "keep"},
        ]
        course = {"courseId": "1", "classId": "a"}
        new = [{"courseId": "1", "classId": "a", "title": "new"}]

        merged = dashboard._merge_course_items(old, course, new)

        self.assertEqual([item["title"] for item in merged], ["keep", "new"])

    def test_partial_refresh_retains_failed_course_cache(self):
        courses = [
            {"courseId": "1", "classId": "a", "name": "课程一"},
            {"courseId": "2", "classId": "b", "name": "课程二"},
        ]
        old_homework = [
            {"courseId": "1", "classId": "a", "title": "旧一"},
            {"courseId": "2", "classId": "b", "title": "旧二"},
        ]
        new_homework = [{"courseId": "1", "classId": "a", "title": "新一"}]
        saved = {}

        def load_cache(name):
            if name == "courses":
                return {"courses": courses}
            return {"items": old_homework} if name == "homework" else {"items": []}

        def save_cache(name, value):
            saved[name] = value

        def fetch_homework(course, **_kwargs):
            if course["courseId"] == "2":
                raise RuntimeError("temporary failure")
            return new_homework

        fake_session = MagicMock()
        with (
            patch("backend.app.build_session", return_value=fake_session),
            patch("backend.app.verify_login", return_value=True),
            patch("backend.app.fetch_courses", return_value=courses),
            patch("backend.app.fetch_course_encs", return_value={"work": "a" * 32, "exam": "b" * 32}),
            patch("backend.app.fetch_homework", side_effect=fetch_homework),
            patch("backend.app.fetch_exam", return_value=[]),
            patch("backend.app._load_cache", side_effect=load_cache),
            patch("backend.app._save_cache", side_effect=save_cache),
            patch("backend.app.time.sleep"),
        ):
            response = self.client.post("/api/refresh", headers=self.proxy_headers)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["partial"])
        titles = {item["title"] for item in saved["homework"]["items"]}
        self.assertEqual(titles, {"新一", "旧二"})
        fake_session.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
