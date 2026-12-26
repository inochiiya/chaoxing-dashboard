import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend import app
from backend.settings import DEFAULTS, load_settings


class SettingsTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "config").mkdir()
        self.file = self.root / "config/settings.json"

    def test_default_file_and_environment(self):
        self.assertEqual(load_settings(self.root, {}), DEFAULTS)
        self.file.write_text(json.dumps({"port": 19000, "home_url": "https://example.org/"}))
        self.assertEqual(load_settings(self.root, {})["port"], 19000)
        cfg = load_settings(self.root, {"CHAOXING_PORT": "19001", "CHAOXING_OPEN_BROWSER": "0"})
        self.assertEqual(cfg["port"], 19001)
        self.assertFalse(cfg["open_browser"])
        self.assertEqual(cfg["home_url"], "https://example.org/")

    def test_invalid_settings_fail_closed(self):
        for bad in [{"mode": "proxy"}, {"mode": "other"}, {"port": True}, {"port": 65536},
                    {"home_url": "javascript:alert(1)"}, {"browser_url": "//bad"},
                    {"open_browser": "false"}, {"proxy_header": "Authorization"}]:
            self.file.write_text(json.dumps(bad))
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                load_settings(self.root, {})

    def test_missing_profile_does_not_disable_proxy(self):
        (self.root / "data").mkdir()
        (self.root / "data/chaoxing-proxy-token").write_text("a" * 64)
        with self.assertRaises(ValueError):
            load_settings(self.root, {})
        self.file.write_text('{"mode":"proxy"}')
        self.assertEqual(load_settings(self.root, {})["mode"], "proxy")

    @patch.dict(app.SETTINGS, DEFAULTS)
    @patch.object(app, "APP_PORT", 19001)
    @patch.object(app, "load_config", return_value={})
    def test_local_only_and_same_origin_writes(self, _config):
        client = app.app.test_client()
        url = "http://127.0.0.1:19001"
        path = "/api/config/cookie"
        self.assertEqual(client.get("/api/config", base_url=url).json["homeUrl"], "")
        self.assertEqual(client.get("/api/config", base_url="http://bad.example").status_code, 403)
        headers = {"Origin": url, "X-Dashboard-Request": "1"}
        for invalid in [{}, {"Origin": url}, {**headers, "Origin": "https://bad.example"},
                        {**headers, "Sec-Fetch-Site": "cross-site"}]:
            self.assertEqual(client.post(path, base_url=url, headers=invalid, json={}).status_code, 403)
        self.assertEqual(client.post(path, base_url=url, headers=headers, json={}).status_code, 400)
