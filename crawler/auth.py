"""Cookie configuration, session construction, and login verification."""

import json
import os
import tempfile
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config" / "account.json"

CHAOXING_COOKIE_DOMAIN = ".chaoxing.com"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def load_config() -> dict:
    """读取配置文件，不存在则返回空配置。"""
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_config(config: dict) -> None:
    """Atomically save configuration to avoid a truncated credential file."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=CONFIG_PATH.parent,
            prefix=f".{CONFIG_PATH.name}.",
            suffix=".tmp",
            delete=False,
        ) as file:
            json.dump(config, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
            temp_path = Path(file.name)
        os.replace(temp_path, CONFIG_PATH)
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink()


def cookie_string_to_dict(cookie_str: str) -> dict:
    """将 Cookie 字符串解析为 {name: value} 字典。"""
    result = {}
    for item in cookie_str.split(";"):
        item = item.strip()
        if not item or "=" not in item:
            continue
        name, _, value = item.partition("=")
        result[name.strip()] = value.strip()
    return result


def get_cookie() -> str:
    """Read the manually configured Cookie string."""
    config = load_config()
    return config.get("cookie", "").strip()


def build_session(cookie: str = "") -> requests.Session:
    """构建带 Cookie 的 requests.Session。"""
    session = requests.Session()
    session.headers.update(HEADERS)
    cookie = cookie or get_cookie()
    if cookie:
        cookie_dict = cookie_string_to_dict(cookie)
        for name, value in cookie_dict.items():
            session.cookies.set(
                name,
                value,
                domain=CHAOXING_COOKIE_DOMAIN,
                path="/",
            )
    return session


def verify_login(session: requests.Session | None = None) -> bool:
    """验证登录态是否有效。"""
    owns_session = session is None
    session = session or build_session()
    try:
        resp = session.get(
            "https://i.chaoxing.com/base",
            allow_redirects=True,
            timeout=10,
        )
        if "passport" in resp.url or "login" in resp.url.lower():
            return False
        return resp.status_code == 200
    except requests.RequestException:
        return False
    finally:
        if owns_session:
            session.close()
