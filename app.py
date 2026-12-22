"""Flask entry point and API routes for the local dashboard."""

import hmac
import json
import logging
import os
import re
import tempfile
import threading
import time
import webbrowser
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from crawler.auth import LoginRequired, build_session, load_config, save_config, verify_login
from crawler.common import fetch_course_encs
from crawler.courses import fetch_courses
from crawler.exam import fetch_exam
from crawler.homework import fetch_homework

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
PROXY_TOKEN_FILE = DATA_DIR / "chaoxing-proxy-token"
LOG_DIR = BASE_DIR / "logs"
DATA_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 4


class StripAnsiFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = ANSI_ESCAPE.sub("", record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                ANSI_ESCAPE.sub("", value) if isinstance(value, str) else value
                for value in record.args
            )

        message = record.getMessage()
        status_match = re.search(r'"\s+(\d{3})(?:\s|$)', message)
        if message.startswith("WARNING:"):
            record.levelno = logging.WARNING
            record.levelname = "WARNING"
        elif status_match:
            status_code = int(status_match.group(1))
            if status_code >= 500:
                record.levelno = logging.ERROR
                record.levelname = "ERROR"
            elif status_code >= 400:
                record.levelno = logging.WARNING
                record.levelname = "WARNING"
        return True


def configure_logging() -> None:
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    strip_ansi = StripAnsiFilter()

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    console.addFilter(strip_ansi)

    app_file = RotatingFileHandler(
        LOG_DIR / "chaoxing-app.log",
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
        delay=True,
    )
    app_file.setFormatter(formatter)
    app_file.addFilter(strip_ansi)

    access_file = RotatingFileHandler(
        LOG_DIR / "chaoxing-access.log",
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
        delay=True,
    )
    access_file.setFormatter(formatter)
    access_file.addFilter(strip_ansi)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers.clear()
    root_logger.addHandler(console)
    root_logger.addHandler(app_file)

    access_logger = logging.getLogger("werkzeug")
    access_logger.setLevel(logging.INFO)
    access_logger.handlers.clear()
    access_logger.addHandler(console)
    access_logger.addHandler(access_file)
    access_logger.propagate = False


configure_logging()

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 128 * 1024
_REFRESH_LOCK = threading.Lock()
APP_PORT = int(os.environ.get("CHAOXING_PORT", "18100"))
LOCAL_URL = f"http://127.0.0.1:{APP_PORT}"
BROWSER_URL = os.environ.get(
    "CHAOXING_BROWSER_URL",
    "http://127.0.0.1/apps/chaoxing/",
)


@app.before_request
def protect_local_api():
    """Require the authenticated local proxy for writes."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return None

    try:
        expected_token = PROXY_TOKEN_FILE.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        expected_token = ""
    supplied_token = request.headers.get("X-Inochi-Chaoxing-Proxy-Token", "")
    if (
        not re.fullmatch(r"[0-9a-f]{64}", expected_token)
        or not re.fullmatch(r"[0-9a-f]{64}", supplied_token)
        or not hmac.compare_digest(expected_token, supplied_token)
    ):
        return jsonify({"ok": False, "error": "请通过主站登录后再执行此操作"}), 403

    # Nginx sets the external scheme after passing Basic Auth and admission checks.
    origin = request.headers.get("Origin")
    scheme = request.headers.get("X-Forwarded-Proto", request.scheme)
    fetch_site = request.headers.get("Sec-Fetch-Site")
    if (origin and origin != f"{scheme}://{request.host}") or (
        fetch_site and fetch_site != "same-origin"
    ):
        return jsonify({"ok": False, "error": "拒绝跨站请求"}), 403
    return None


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def _cache_path(name: str) -> Path:
    return DATA_DIR / f"{name}.json"


def _load_cache(name: str) -> dict:
    path = _cache_path(name)
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except (json.JSONDecodeError, OSError):
        return {}


def _save_cache(name: str, data) -> None:
    """Atomically replace one cache file."""
    path = _cache_path(name)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
            temp_path = Path(file.name)
        os.replace(temp_path, path)
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink()


def _course_key(item: dict) -> tuple[str, str]:
    return str(item.get("courseId", "")), str(item.get("classId", ""))


def _merge_course_items(
    items: list[dict],
    course: dict,
    new_items: list[dict],
) -> list[dict]:
    key = _course_key(course)
    return [item for item in items if _course_key(item) != key] + new_items


@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/static/<path:filename>")
def static_files(filename):
    return send_from_directory(STATIC_DIR, filename)


@app.route("/api/config", methods=["GET"])
def api_get_config():
    config = load_config()
    return jsonify({"hasCookie": bool(config.get("cookie", "").strip())})


@app.errorhandler(LoginRequired)
def login_required(_error):
    saving = request.endpoint == "api_set_cookie"
    message = ("未保存 Cookie，请从已登录的学习通课程列表重新复制完整 Cookie。"
               if saving else "学习通登录态已失效或不完整，请重新登录学习通并更新 Cookie。")
    return jsonify(ok=False, code="LOGIN_REQUIRED", loginValid=False, error=message), 400 if saving else 401


def _course_access(session):
    """Validate course access once and reuse the result during refresh."""
    try:
        if not verify_login(session):
            raise LoginRequired
        courses = fetch_courses(session=session)
    except LoginRequired:
        raise
    except Exception as exc:
        app.logger.warning("Course list unavailable (%s)", type(exc).__name__)
        return None, (jsonify(ok=False, code="COURSE_UNAVAILABLE",
                              error="无法读取学习通课程列表，请检查网络或稍后重试。"), 502)
    if not courses:
        return None, (jsonify(ok=False, code="COURSE_EMPTY",
                              error="未读取到正在学的课程，请检查学习通课程列表。"), 502)
    return courses, None


@app.route("/api/config/cookie", methods=["POST"])
def api_set_cookie():
    data = request.get_json(silent=True) or {}
    cookie = data.get("cookie", "")
    cookie = cookie.strip() if isinstance(cookie, str) else ""
    if not cookie:
        return jsonify({"ok": False, "error": "Cookie 不能为空"}), 400
    if len(cookie) > 64 * 1024:
        return jsonify({"ok": False, "error": "Cookie 内容过长"}), 400

    with build_session(cookie) as session:
        _, failure = _course_access(session)
        if failure:
            return failure

    config = load_config()
    config["cookie"] = cookie
    save_config(config)
    return jsonify({"ok": True, "loginValid": True})


@app.route("/api/auth/status", methods=["GET"])
def api_auth_status():
    with build_session() as session:
        try:
            _, failure = _course_access(session)
        except LoginRequired:
            return jsonify(loginValid=False, code="LOGIN_REQUIRED")
    return failure or jsonify(loginValid=True)


@app.route("/api/courses", methods=["GET"])
def api_courses():
    return jsonify(_load_cache("courses").get("courses", []))


@app.route("/api/homework", methods=["GET"])
def api_homework():
    return jsonify(_load_cache("homework").get("items", []))


@app.route("/api/exam", methods=["GET"])
def api_exam():
    return jsonify(_load_cache("exam").get("items", []))


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    """Refresh all active courses, retaining old data for failed courses."""
    if not _REFRESH_LOCK.acquire(blocking=False):
        return jsonify({"ok": False, "error": "已有刷新任务正在执行，请稍后再试"}), 409

    session = build_session()
    try:
        courses, failure = _course_access(session)
        if failure:
            return failure

        active_keys = {_course_key(course) for course in courses}
        old_homework = _load_cache("homework").get("items", [])
        old_exam = _load_cache("exam").get("items", [])
        homework_items = [item for item in old_homework if _course_key(item) in active_keys]
        exam_items = [item for item in old_exam if _course_key(item) in active_keys]
        errors = []

        for course in courses:
            try:
                encs = fetch_course_encs(session, course)
            except LoginRequired:
                raise
            except Exception as error:  # noqa: BLE001
                errors.append(f"课程[{course.get('name')}]上下文: {error}")
                time.sleep(0.3)
                continue

            if not encs["work"]:
                errors.append(f"作业[{course.get('name')}]: 未找到 workEnc，已保留旧数据")
            else:
                try:
                    items = fetch_homework(course, session=session, work_enc=encs["work"])
                    homework_items = _merge_course_items(homework_items, course, items)
                except LoginRequired:
                    raise
                except Exception as error:  # noqa: BLE001
                    errors.append(f"作业[{course.get('name')}]: {error}")

            if not encs["exam"]:
                errors.append(f"考试[{course.get('name')}]: 未找到 examEnc，已保留旧数据")
            else:
                try:
                    items = fetch_exam(course, session=session, exam_enc=encs["exam"])
                    exam_items = _merge_course_items(exam_items, course, items)
                except LoginRequired:
                    raise
                except Exception as error:  # noqa: BLE001
                    errors.append(f"考试[{course.get('name')}]: {error}")

            time.sleep(0.3)

        updated_at = datetime.now().isoformat()
        metadata = {"updatedAt": updated_at, "partial": bool(errors), "errors": errors}
        _save_cache("courses", {"courses": courses, **metadata})
        _save_cache("homework", {"items": homework_items, **metadata})
        _save_cache("exam", {"items": exam_items, **metadata})

        return jsonify(
            {
                "ok": True,
                "partial": bool(errors),
                "courseCount": len(courses),
                "homeworkCount": len(homework_items),
                "examCount": len(exam_items),
                "errors": errors,
                "updatedAt": updated_at,
            }
        )
    finally:
        session.close()
        _REFRESH_LOCK.release()


@app.route("/api/meta", methods=["GET"])
def api_meta():
    def metadata(name: str) -> dict:
        cache = _load_cache(name)
        return {
            "updatedAt": cache.get("updatedAt"),
            "partial": bool(cache.get("partial")),
            "errors": cache.get("errors", []),
        }

    courses = metadata("courses")
    homework = metadata("homework")
    exam = metadata("exam")
    return jsonify(
        {
            "coursesUpdatedAt": courses["updatedAt"],
            "homeworkUpdatedAt": homework["updatedAt"],
            "examUpdatedAt": exam["updatedAt"],
            "partial": homework["partial"] or exam["partial"],
            "errors": list(dict.fromkeys(homework["errors"] + exam["errors"])),
        }
    )


if __name__ == "__main__":
    if os.environ.get("CHAOXING_OPEN_BROWSER") == "1":
        browser_timer = threading.Timer(1.0, webbrowser.open, args=(BROWSER_URL,))
        browser_timer.daemon = True
        browser_timer.start()
    app.logger.info("Starting Chaoxing Dashboard on %s", LOCAL_URL)
    app.run(
        host="127.0.0.1",
        port=APP_PORT,
        debug=os.environ.get("CHAOXING_DEBUG") == "1",
    )
