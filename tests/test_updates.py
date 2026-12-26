import json
import unittest
from unittest.mock import patch

import requests

from backend import app
from backend import updates


@patch.object(updates, "VERSION", "1.9.0")
class UpdateTests(unittest.TestCase):
    def setUp(self):
        http = patch("backend.updates.requests.get")
        self.get = http.start()
        self.addCleanup(http.stop)
        self.response = self.get.return_value.__enter__.return_value
        self.response.status_code = 200
        self.response.headers = {"Content-Type": "application/json; charset=utf-8"}

    def release(self, **payload):
        self.response.iter_content.return_value = [json.dumps(payload).encode()]
        return updates.check_release()

    def test_version_order_and_trusted_links(self):
        release = self.release(tag_name="v1.10.0", body="Notes", html_url="https://bad.example")
        self.assertTrue(release["newer"])
        self.assertEqual(release["url"], updates.REPO_URL + "/releases/tag/v1.10.0")
        self.assertEqual(release["notes"], "Notes")
        self.assertFalse(self.release(tag_name="1.9.0")["newer"])
        self.assertFalse(self.release(tag_name="v1.8.9")["newer"])
        self.assertFalse(self.get.call_args.kwargs["allow_redirects"])

    def test_reject_unexpected_payload(self):
        for payload in [{}, {"tag_name": "bad"}, {"tag_name": "v2.0.0", "draft": True},
                        {"tag_name": "v2.0.0", "prerelease": True}]:
            self.assertIn("error", self.release(**payload))
        self.response.iter_content.return_value = [b"x" * (updates.LIMIT + 1)]
        self.assertIn("error", updates.check_release())

    def test_private_repo_rate_limit_and_timeout(self):
        for status in (404, 403, 429, 500):
            self.response.status_code = status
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
        self.response.status_code = 404
        result = client.post("/api/updates/check", base_url=url,
                             headers={"Origin": url, "X-Dashboard-Request": "1"})
        self.assertIn("error", result.json)
        self.get.assert_called_once()
