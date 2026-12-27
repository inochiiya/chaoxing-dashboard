"""Exercise the public refresh API without network access or real account data."""
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import requests

from backend import app, refresh_guard
from backend.crawler.auth import AccessBlocked
from backend.crawler.common import InvalidList

COURSE = dict(courseId="1", classId="2", name="private-course")
TASK = dict(courseId="1", classId="2", workId="3", title="private-task", status="待交")


class RefreshGuardTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.clock = MagicMock(return_value=1_800_000_000.5)
        self.session = MagicMock(request_count=5)
        self.session.__enter__.return_value = self.session
        for setting in (
            patch.dict(app.SETTINGS, mode="standalone"),
            patch.object(refresh_guard, "now", self.clock),
            patch("requests.Session.send", side_effect=AssertionError("unexpected network access")),
            patch.multiple(
                app, DATA_DIR=self.directory, _progress={"running": False, "jobId": None},
                build_session=MagicMock(return_value=self.session), verify_login=MagicMock(return_value=True),
                fetch_courses=MagicMock(return_value=[COURSE]),
                fetch_course_encs=MagicMock(return_value={"work": "private-enc", "exam": "private-enc"}),
                fetch_homework=MagicMock(return_value=[TASK]), fetch_exam=MagicMock(return_value=[]),
            ),
        ):
            setting.start()
            self.addCleanup(setting.stop)
        self.client = app.app.test_client()
        app._save_course_scope({app.course_scope.course_id(COURSE): dict(COURSE, listed=True, included=True)})

    def refresh(self, **body):
        return self.client.post("/api/refresh", base_url=app.LOCAL_URL, json=body,
                                headers={"Origin": app.LOCAL_URL, "X-Dashboard-Request": "1"})

    def guard(self, path="/api/refresh/status"):
        return self.client.get(path, base_url=app.LOCAL_URL).get_json()["guard"]

    def assert_blocked(self, **body):
        count = app.build_session.call_count
        response = self.refresh(**body)
        self.assertGreaterEqual(response.status_code, 400)
        self.assertFalse(response.get_json()["ok"])
        self.assertEqual(app.build_session.call_count, count)

    def test_success_blocks_all_tabs_and_rounds_remaining_time_up(self):
        self.assertTrue(self.refresh().get_json()["ok"])
        self.assertEqual(self.guard()["remaining"], 60)
        self.assertEqual(self.guard("/api/meta")["requestCount"], 5)
        self.client = app.app.test_client()
        self.clock.return_value += 59.75
        self.assertEqual(self.guard()["remaining"], 1)
        self.assert_blocked(background=True)
        self.assert_blocked(force=True)
        self.clock.return_value += 0.25
        self.assertEqual(self.guard()["remaining"], 0)
        self.assertEqual(self.refresh(retry=True).status_code, 400)
        app.build_session.assert_called_once()
        self.assertTrue(self.refresh().get_json()["ok"])

    def test_partial_retry_only_revisits_failures_after_thirty_seconds(self):
        app.fetch_exam.side_effect = InvalidList()
        self.assertTrue(self.refresh().get_json()["partial"])
        guard = self.guard()
        self.assertEqual((guard["remaining"], guard["retryRemaining"]), (60, 30))
        self.clock.return_value += 29
        self.assert_blocked(retry=True)
        self.clock.return_value += 1
        self.assert_blocked()
        app.fetch_exam.side_effect = None
        self.session.request_count = 4
        self.assertFalse(self.refresh(retry=True).get_json()["partial"])
        self.assertEqual(self.guard()["requestCount"], 4)
        app.fetch_homework.assert_called_once()
        self.assertEqual(app.fetch_exam.call_count, 2)

    def test_network_failure_uses_short_cooldown(self):
        app.verify_login.side_effect = requests.Timeout("private-network-error")
        response = self.refresh().get_json()
        self.assertEqual(response["code"], "NETWORK_ERROR")
        self.assertNotIn("private-network-error", str(response))
        self.assertEqual(self.guard()["remaining"], 15)
        self.assert_blocked()
        self.clock.return_value += 15
        app.verify_login.side_effect = None
        self.assertTrue(self.refresh().get_json()["ok"])

    def test_captcha_aborts_before_cache_writes_and_survives_restart(self):
        app._save_cache("courses", {"courses": [COURSE]})
        app._save_cache("homework", {"items": [dict(TASK, status="已交")]})
        app._save_cache("exam", {"items": []})
        app.fetch_courses.return_value = [COURSE, dict(COURSE, courseId="9")]
        app._save_course_scope({app.course_scope.course_id(c): dict(c, listed=True, included=True)
                                for c in app.fetch_courses.return_value})
        before = {p: p.read_bytes() for p in self.directory.glob("*.json")}
        app.fetch_exam.side_effect = AccessBlocked("CAPTCHA_REQUIRED")
        self.assertEqual(self.refresh().get_json()["code"], "CAPTCHA_REQUIRED")
        app.fetch_course_encs.assert_called_once()
        app.fetch_homework.assert_called_once()
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        saved = (self.directory / "refresh_state.json").read_text("utf-8")
        self.assertNotIn("private-", saved)
        self.assert_blocked(recheck=True)
        app._progress = {"running": False, "jobId": None}
        self.clock.return_value += 3600
        self.assertTrue(self.guard()["manual"])
        self.assertEqual(self.guard()["code"], "CAPTCHA_REQUIRED")
        self.assertEqual(self.guard()["requestCount"], 5)
        self.assert_blocked()
        self.assert_blocked(retry=True)
        app.fetch_exam.side_effect = None
        app.fetch_courses.return_value = [COURSE]
        self.assertTrue(self.refresh(recheck=True).get_json()["ok"])
        self.assertFalse(self.guard()["manual"])

    def test_denied_course_access_requires_manual_recheck(self):
        app.fetch_course_encs.side_effect = AccessBlocked("ACCESS_DENIED")
        self.assertEqual(self.refresh().get_json()["code"], "ACCESS_DENIED")
        app.fetch_homework.assert_not_called()
        app.fetch_exam.assert_not_called()
        self.clock.return_value += 60
        self.assertTrue(self.guard()["manual"])
        self.assert_blocked()
        app.fetch_course_encs.side_effect = None
        self.assertTrue(self.refresh(recheck=True).get_json()["ok"])

    def test_rate_limit_uses_longer_delay_and_blocks_all_refresh_paths(self):
        for delay, expected in ((12, 600), (900, 900)):
            with self.subTest(delay=delay):
                app.fetch_courses.side_effect = AccessBlocked("RATE_LIMITED", retry_after=delay)
                response = self.refresh()
                self.assertEqual(response.status_code, 429)
                self.assertEqual(response.headers["Retry-After"], str(expected))
                self.assertEqual(response.get_json()["code"], "RATE_LIMITED")
                self.assertEqual(self.guard()["remaining"], expected)
                self.clock.return_value += expected - 1
                self.assert_blocked()
                self.assert_blocked(recheck=True)
                self.assert_blocked(retry=True)
                calls = app.build_session.call_count
                status = self.client.get("/api/auth/status", base_url=app.LOCAL_URL)
                self.assertEqual(status.status_code, 429)
                self.assertEqual(app.build_session.call_count, calls)
                self.clock.return_value += 1
        app.fetch_course_encs.assert_not_called()
        app.fetch_courses.side_effect = None
        self.assertTrue(self.refresh().get_json()["ok"])

    def test_rate_limit_also_stops_account_probes(self):
        app.verify_login.side_effect = AccessBlocked("RATE_LIMITED", retry_after=950)
        self.assertEqual(self.refresh().status_code, 429)
        app.build_session.reset_mock()
        headers = {"Origin": app.LOCAL_URL, "X-Dashboard-Request": "1"}
        for response in (
            self.client.get("/api/auth/status", base_url=app.LOCAL_URL),
            self.client.post("/api/config/cookie", base_url=app.LOCAL_URL,
                             json={"cookie": "test=fake"}, headers=headers),
        ):
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.headers["Retry-After"], "950")
        app.build_session.assert_not_called()

    def test_background_stop_publishes_failure_and_count(self):
        stopped = threading.Event()
        publish = app._publish

        def record(**values):
            publish(**values)
            if values.get("running") is False:
                stopped.set()

        app.fetch_homework.side_effect = AccessBlocked("RATE_LIMITED")
        with patch.object(app, "_publish", side_effect=record):
            queued = self.refresh(background=True)
            self.assertEqual(queued.status_code, 202)
            self.assertTrue(stopped.wait(3))
        progress = self.client.get("/api/refresh/status", base_url=app.LOCAL_URL).get_json()
        self.assertFalse(progress["running"])
        self.assertEqual(progress["jobId"], queued.get_json()["jobId"])
        self.assertEqual(progress["result"]["code"], "RATE_LIMITED")
        self.assertEqual(progress["guard"]["requestCount"], 5)
        self.assertEqual(progress["guard"]["remaining"], 600)
        self.assertFalse((self.directory / "homework.json").exists())
        app.fetch_exam.assert_not_called()

    def test_single_list_http_error_preserves_other_results(self):
        app.fetch_homework.side_effect = requests.HTTPError("private-request")
        result = self.refresh().get_json()
        self.assertTrue(result["partial"])
        self.assertNotIn("private-request", str(result))
        self.assertEqual(self.guard()["retryRemaining"], 30)
        app.fetch_exam.assert_called_once()

    def test_network_failure_in_exam_does_not_write_partial_snapshot(self):
        app.fetch_exam.side_effect = requests.ConnectionError("private-request")
        response = self.refresh().get_json()
        self.assertEqual(response["code"], "NETWORK_ERROR")
        self.assertEqual(self.guard()["remaining"], 15)
        self.assertFalse((self.directory / "homework.json").exists())
        self.assertNotIn("private-request", str(response))

    def test_interrupted_refresh_reserves_cooldown_before_contacting_server(self):
        state = self.directory / "refresh_state.json"
        snapshots = []

        def login(_session):
            snapshots.append(state.read_bytes())
            return True

        app.verify_login.side_effect = login
        self.assertTrue(self.refresh().get_json()["ok"])
        # Recreate the state left on disk if the process exited during login.
        state.write_bytes(snapshots[0])
        app._progress = {"running": False, "jobId": None}
        self.assertEqual(self.guard()["code"], "INTERRUPTED")
        self.assert_blocked()
        self.clock.return_value += 60
        self.assertTrue(self.refresh().get_json()["ok"])

    def test_unreadable_guard_does_not_reset_protection(self):
        state = self.directory / "refresh_state.json"
        state.write_text("{", encoding="utf-8")
        self.assertEqual(self.guard()["code"], "STATE_ERROR")
        self.assert_blocked()
        self.assert_blocked(recheck=True)
        self.assertEqual(state.read_text("utf-8"), "{")
