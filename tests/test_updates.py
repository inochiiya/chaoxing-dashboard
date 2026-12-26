import io
import json
import unittest
from unittest.mock import patch

import requests

from backend import app, updates


def page(payload, *, more=False, status=200):
    response = requests.Response()
    response.status_code = status
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    if more:
        response.headers["Link"] = '<https://bad.example/page>; rel="next"'
    response.raw = io.BytesIO(json.dumps(payload).encode())
    return response


@patch.object(updates, "VERSION", "1.9.0")
class UpdateTests(unittest.TestCase):
    def setUp(self):
        http = patch("backend.updates.requests.get")
        self.get = http.start()
        self.addCleanup(http.stop)

    def test_all_newer_versions_across_pages_in_numeric_order(self):
        notes = "### 修复\n" + "a" * 12001
        self.get.side_effect = [
            page([{"tag_name": "1.10.0", "body": None},
                  {"tag_name": "v1.9.0"}, {"tag_name": "1.8.0"},
                  {"tag_name": "v3.0.0", "draft": True},
                  {"tag_name": "v4.0.0", "prerelease": True},
                  {"tag_name": "v5.0.0-rc1"}], more=True),
            page([{"tag_name": "v1.10.0", "body": "duplicate"},
                  {"tag_name": "v2.0.0", "body": notes, "html_url": "https://bad.example",
                   "published_at": "2026-12-27T09:10:00Z"},
                  {"tag_name": "v1.9.1"}]),
        ]
        result = updates.check_release()
        self.assertTrue(result["newer"])
        self.assertEqual(result["version"], "2.0.0")
        self.assertEqual(result["url"], updates.REPO_URL + "/releases/tag/v2.0.0")
        self.assertEqual(result["notes"], notes)
        self.assertEqual(result["releases"], [
            {"version": "2.0.0", "published": "2026-12-27", "notes": notes},
            {"version": "1.10.0", "published": "", "notes": ""},
            {"version": "1.9.1", "published": "", "notes": ""},
        ])
        self.assertEqual(self.get.call_count, 2)
        for number, call in enumerate(self.get.call_args_list, 1):
            self.assertEqual(call.args, (updates.RELEASES_URL,))
            self.assertEqual(call.kwargs["params"]["page"], number)
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertEqual(call.kwargs["headers"], {"Accept": "application/vnd.github+json"})

    def test_current_or_ahead(self):
        for tag in ("v1.9.0", "1.8.9"):
            self.get.return_value = page([{"tag_name": tag}])
            result = updates.check_release()
            self.assertFalse(result["newer"])
            self.assertEqual(result["releases"], [])

    def test_unusable_or_malformed_releases(self):
        for payload in [{}, [], [None], [{"tag_name": "bad"}],
                        [{"tag_name": "v2.0.0", "draft": True}],
                        [{"tag_name": "v2.0.0", "prerelease": True}],
                        [{"tag_name": "v2.0.0", "body": []}]]:
            self.get.return_value = page(payload)
            self.assertIn("error", updates.check_release())

    def test_incomplete_history_is_never_returned_as_success(self):
        releases = [{"tag_name": "v2.0.0"}]
        self.get.side_effect = [page(releases, more=True), page({}, status=429)]
        self.assertIn("error", updates.check_release())
        with patch.object(updates, "MAX_PAGES", 1):
            self.get.side_effect = [page(releases, more=True)]
            self.assertIn("error", updates.check_release())
        with patch.object(updates, "LIMIT", len(json.dumps(releases)) + 1):
            self.get.side_effect = [page(releases, more=True), page(releases)]
            self.assertIn("error", updates.check_release())

    def test_deadline_spans_all_pages(self):
        with patch.object(updates.time, "monotonic", side_effect=[0, 0, 1, updates.TIME_BUDGET]):
            self.get.return_value = page([{"tag_name": "v1.9.0"}], more=True)
            self.assertIn("超时", updates.check_release()["error"])
        self.get.assert_called_once()

    def test_private_repo_rate_limit_and_timeout(self):
        for status in (404, 403, 429, 500):
            self.get.return_value = page({}, status=status)
            self.assertIn("error", updates.check_release())
        self.get.side_effect = requests.Timeout
        self.assertIn("error", updates.check_release())

    @patch.dict(app.SETTINGS, mode="standalone")
    def test_only_on_manual_request(self):
        client = app.app.test_client()
        url = f"http://127.0.0.1:{app.APP_PORT}"
        with patch("backend.app.load_config", return_value={}):
            self.assertIn("version", client.get("/api/config", base_url=url).json)
        self.assertEqual(client.post("/api/updates/check", base_url=url).status_code, 403)
        self.get.assert_not_called()
        self.get.return_value = page([{"tag_name": "v2.0.0"}, {"tag_name": "v1.9.1"}])
        result = client.post("/api/updates/check", base_url=url,
                             headers={"Origin": url, "X-Dashboard-Request": "1"})
        self.assertEqual(len(result.json["releases"]), 2)
        self.get.assert_called_once()
