"""Cookie configuration, session construction, and login verification."""

import json
import math
import os
import re
import tempfile
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from ..settings import ROOT

CONFIG_PATH = ROOT / "config" / "account.json"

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


class CourseSession(requests.Session):
    """Count each HTTP attempt, including redirect hops and failed sends."""

    def __init__(self):
        super().__init__()
        self.request_count = 0

    def send(self, request, **kwargs):
        self.request_count += 1
        return super().send(request, **kwargs)


def build_session(cookie: str = "") -> CourseSession:
    """构建带 Cookie 的 requests.Session。"""
    session = CourseSession()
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


class LoginRequired(Exception):
    """Chaoxing returned its login page instead of protected content."""


class AccessBlocked(Exception):
    """Stop the current refresh without retaining remote content or URLs."""

    def __init__(self, code: str, retry_after: int = 0):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


def _retry_after(response: requests.Response) -> int:
    value = response.headers.get("Retry-After")
    if not isinstance(value, str):
        return 0
    value = value.strip()
    if re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is not None:
            return max(0, math.ceil(date.timestamp() - time.time()))
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    return 0


# Fast path for normal pages, including navigation links and scripts mentioning 登录.
_NOTICE = re.compile(
    r"验证|频繁|过多|过快|拒绝|无权|禁止访问|请(?:先|重新)登录|登录(?:已)?(?:失效|过期)"
    r"|password|captcha|too\s*many\s*requests|access\s*denied", re.I
)
_HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)


def _check_page(response: requests.Response) -> None:
    html = response.text
    if not _NOTICE.search(html):
        return
    soup = BeautifulSoup(html, "html.parser")
    for node in soup.select('template, [hidden], [aria-hidden="true"], .hidden, .hide'):
        node.decompose()
    for node in soup.find_all(style=_HIDDEN_STYLE):
        node.decompose()

    # A title mentioning a captcha is not a challenge. Exam pages also preload
    # a verification dialog outside .task-list, even when the list is empty.
    if (soup.select_one("li.course[courseid][clazzid], li p.overHidden2")
            or soup.find(id=["workEnc", "examEnc"], value=re.compile(r"^[0-9a-f]{32}$", re.I))):
        return
    page = soup.select_one(".task-list") or soup
    text = re.sub(r"\s+", "", page.get_text()).lower()
    # Login forms may themselves require an OTP. Send the user to Cookie setup.
    if (page.select_one('form input[type="password"], form[action*="login" i]')
            or re.search(r"请(?:先|重新)登录|登录(?:已)?(?:失效|过期)", text)):
        raise LoginRequired
    if (re.search(r"(?:请(?:先)?(?:输入|填写|完成|进行|通过|拖动滑块完成)|需要)"
                  r"(?:图形|图片|安全|人机|滑动|滑块)?验证", text)
            or text in {"安全验证", "人机验证", "验证码", "captcha"}
            or page.select_one('form input[name*="captcha" i], form input[placeholder*="验证码"]')):
        raise AccessBlocked("CAPTCHA_REQUIRED")
    if re.search(r"(?:访问|请求|操作)(?:次数)?(?:(?:过于|太|过)?频繁|过多|过快)|toomanyrequests", text):
        raise AccessBlocked("RATE_LIMITED", _retry_after(response))
    if re.search(r"无权访问|禁止访问|拒绝访问|访问被拒绝|accessdenied", text):
        raise AccessBlocked("ACCESS_DENIED")


def check_login_response(response: requests.Response) -> None:
    if response.status_code == 429:
        raise AccessBlocked("RATE_LIMITED", _retry_after(response))
    if response.status_code == 403:
        raise AccessBlocked("ACCESS_DENIED")
    url = urlparse(response.url)
    host = url.hostname or ""
    if (response.status_code == 401 or host.startswith("passport")
            or "login" in url.path.lower()):
        raise LoginRequired
    response.raise_for_status()
    _check_page(response)


def verify_login(session: requests.Session | None = None) -> bool:
    """Check the personal homepage. Course access must be checked separately."""
    owns_session = session is None
    session = session or build_session()
    try:
        resp = session.get(
            "https://i.chaoxing.com/base",
            allow_redirects=True,
            timeout=10,
        )
        check_login_response(resp)
        return resp.status_code == 200
    except LoginRequired:
        return False
    finally:
        if owns_session:
            session.close()
