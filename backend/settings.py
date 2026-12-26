"""Local deployment policy. No account or proxy credentials belong here."""
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
DEFAULTS = {
    "mode": "standalone",
    "port": 18100,
    "open_browser": True,
    "home_url": "",
    "browser_url": "",
    "proxy_header": "X-Chaoxing-Proxy-Token",
}


def load_settings(root=ROOT, env=None):
    env = os.environ if env is None else env
    path = root / "config/settings.json"
    try:
        raw = json.loads(path.read_text("utf-8-sig"))
    except FileNotFoundError:
        raw = {}
    if not isinstance(raw, dict) or raw.keys() - DEFAULTS.keys():
        raise ValueError("settings.json must be an object with supported keys")
    cfg = DEFAULTS | raw
    for key in cfg:
        value = env.get("CHAOXING_" + key.upper())
        if value is None:
            continue
        if key == "port":
            value = int(value)
        elif key == "open_browser":
            value = {"1": True, "0": False, "true": True, "false": False}.get(value.lower())
        cfg[key] = value
    if cfg["mode"] not in ("standalone", "proxy"):
        raise ValueError("Invalid mode")
    if type(cfg["port"]) is not int or not 1 <= cfg["port"] <= 65535:
        raise ValueError("Invalid port (1-65535)")
    if not isinstance(cfg["open_browser"], bool):
        raise ValueError("Invalid open_browser")
    for key in ("browser_url", "home_url"):
        url = cfg[key]
        if url == "":
            continue
        if not isinstance(url, str) or re.search(r"[\\\s\x00-\x1f]", url):
            raise ValueError(f"Invalid {key}")
        parts = urlsplit(url)
        if (parts.scheme not in ("http", "https") or not parts.hostname
                or parts.username is not None or parts.port == 0):
            raise ValueError(f"Invalid {key}")
    header = cfg["proxy_header"]
    if not isinstance(header, str) or not re.fullmatch(r"X-[a-zA-Z0-9-]+-Token", header):
        raise ValueError("Invalid proxy_header")
    token = root / "data/chaoxing-proxy-token"
    if cfg["mode"] == "proxy":
        if not token.is_file() or not re.fullmatch("[a-f0-9]{64}", token.read_text("ascii").strip()):
            raise ValueError("Proxy mode requires a valid data/chaoxing-proxy-token")
    elif token.exists():
        raise ValueError("Proxy token present. Restore proxy settings before starting.")
    return cfg
