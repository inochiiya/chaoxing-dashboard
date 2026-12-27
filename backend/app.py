"""Flask entry point and API routes for the local dashboard."""

import hmac
import json
import logging
import os
import re
import socket
import tempfile
import threading
import time
import webbrowser
import uuid
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from requests import HTTPError, RequestException

from . import refresh_guard
from .settings import ROOT, load_settings
from .updates import VERSION, REPO_URL, check_release
from .crawler.auth import AccessBlocked, LoginRequired, build_session, load_config, save_config, verify_login
from .crawler.common import fetch_course_encs
from .changes import LABELS, compare_tasks, course_key as _course_key
from .crawler.courses import fetch_courses
from .crawler.exam import fetch_exam
from .crawler.homework import fetch_homework
from .crawler.task_progress import fetch_task_progress, requirement

BASE_DIR = ROOT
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
try:
    SETTINGS = load_settings()
except (OSError, ValueError) as exc:
    raise SystemExit(f"Invalid deployment configuration: {exc}") from exc
APP_PORT = SETTINGS["port"]
LOCAL_URL = f"http://127.0.0.1:{APP_PORT}"
BROWSER_URL = SETTINGS["browser_url"] or LOCAL_URL + "/"


@app.before_request
def protect_local_api():
    writing = request.method not in {"GET", "HEAD", "OPTIONS"}
    if SETTINGS["mode"] == "standalone":
        suffix = "" if APP_PORT == 80 else f":{APP_PORT}"
        if request.host not in {"127.0.0.1" + suffix, "localhost" + suffix}:
            return jsonify(ok=False, error="请通过本机地址访问"), 403
        if writing and (
            request.headers.get("Origin") != f"http://{request.host}"
            or request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
            or request.headers.get("X-Dashboard-Request") != "1"
        ):
            return jsonify(ok=False, error="请从本机看板发起操作"), 403
        return None
    if not writing:
        return None

    try:
        expected_token = PROXY_TOKEN_FILE.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        expected_token = ""
    supplied_token = request.headers.get(SETTINGS["proxy_header"], "")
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
    _write_json(_cache_path(name), data)


def _write_json(path, data):
    """Atomically replace a cache or state file."""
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
    return jsonify(homeUrl=SETTINGS["home_url"], hasCookie=bool(config.get("cookie", "").strip()),
                   version=VERSION, repository=REPO_URL)


@app.post("/api/updates/check")
def api_check_updates():
    return jsonify(check_release())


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
    except (LoginRequired, AccessBlocked):
        raise
    except (RequestException, TimeoutError, ConnectionError):
        return None, (jsonify(ok=False, code="NETWORK_ERROR", error=refresh_guard.MESSAGES["NETWORK_ERROR"]), 502)
    except Exception as exc:
        app.logger.warning("Course list unavailable (%s)", type(exc).__name__)
        return None, (jsonify(ok=False, code="COURSE_UNAVAILABLE",
                              error="无法读取学习通课程列表，请检查网络或稍后重试。"), 502)
    if not courses:
        return None, (jsonify(ok=False, code="COURSE_EMPTY",
                              error="未读取到正在学的课程，请检查学习通课程列表。"), 502)
    return courses, None


def _request_count(session):
    count = getattr(session, "request_count", 0)
    return count if isinstance(count, int) else 0


def _guard_state():
    return refresh_guard.status(_cache_path("refresh_state"))


def _store_guard(state):
    _write_json(_cache_path("refresh_state"), state)


def _refusal(state, refusal, retry=False):
    code, error, status = refusal
    response = jsonify(ok=False, code=code, error=error, guard=state)
    if status == 429:
        response.headers["Retry-After"] = str(state["retryRemaining" if retry else "remaining"])
    return response, status


def _blocked_result(exc):
    return (dict(ok=False, code=exc.code, error=refresh_guard.MESSAGES[exc.code]),
            429 if exc.code == "RATE_LIMITED" else 403)


def _validate_account(cookie=None):
    """Do not issue extra login probes during a refresh or a platform restriction."""
    if not _REFRESH_LOCK.acquire(blocking=False):
        return jsonify(ok=False, error="已有刷新任务正在执行，请稍后再试。"), 409
    try:
        state = _guard_state()
        # A deliberate Cookie replacement can repair a blocked session. It never
        # clears the manual guard or reduces a platform-mandated waiting period.
        if not cookie or state["manual"] or state["code"] in {"RATE_LIMITED", "STATE_ERROR"}:
            rejection = refresh_guard.refusal(state, recheck=bool(cookie and state["manual"]))
            if rejection:
                return _refusal(state, rejection)
        started = refresh_guard.now()
        with build_session(cookie or "") as session:
            try:
                _, failure = _course_access(session)
            except AccessBlocked as exc:
                result, status = _blocked_result(exc)
                protection = refresh_guard.finish(started, result, _request_count(session),
                                                  retry_after=exc.retry_after)
                _store_guard(protection)
                return _refusal(_guard_state(), (exc.code, result["error"], status))
            except LoginRequired:
                if cookie:
                    raise
                return jsonify(loginValid=False, code="LOGIN_REQUIRED")
        if failure:
            return failure
        if cookie:
            config = load_config()
            config["cookie"] = cookie
            save_config(config)
        return jsonify(ok=True, loginValid=True)
    finally:
        _REFRESH_LOCK.release()


@app.route("/api/config/cookie", methods=["POST"])
def api_set_cookie():
    data = request.get_json(silent=True) or {}
    cookie = data.get("cookie", "")
    cookie = cookie.strip() if isinstance(cookie, str) else ""
    if not cookie:
        return jsonify({"ok": False, "error": "Cookie 不能为空"}), 400
    if len(cookie) > 64 * 1024:
        return jsonify({"ok": False, "error": "Cookie 内容过长"}), 400

    return _validate_account(cookie)


@app.route("/api/auth/status", methods=["GET"])
def api_auth_status():
    return _validate_account()


@app.route("/api/courses", methods=["GET"])
def api_courses():
    return jsonify(_load_cache("courses").get("courses", []))


@app.route("/api/homework", methods=["GET"])
def api_homework():
    return jsonify(_load_cache("homework").get("items", []))


@app.route("/api/exam", methods=["GET"])
def api_exam():
    return jsonify(_load_cache("exam").get("items", []))


_PROGRESS_LOCK = threading.Lock()
_progress = {"running": False, "jobId": None}


def _publish(**fields):
    with _PROGRESS_LOCK:
        _progress.update(fields)


@app.get("/api/refresh/status")
def refresh_status():
    with _PROGRESS_LOCK:
        return jsonify(dict(_progress, guard=_guard_state()))


def _add_task_progress(session, course, tokens, items, previous):
    eligible = [(item, required) for item in items if (required := requirement(item)) is not None]
    if not eligible:
        return
    _publish(stage="读取章节任务点进度")
    percent = fetch_task_progress(session, course, tokens)
    progress = None
    if percent is not None:
        progress = dict(percent=percent, updatedAt=datetime.now().isoformat(timespec="seconds"))
    else:
        progress = next((exam["taskProgress"] for exam in previous if exam.get("taskProgress")), None)
        if progress:
            progress = dict(progress, stale=True)
    for item, required in eligible:
        item["taskRequirement"] = required
        if progress is not None:
            item["taskProgress"] = progress


def _sync_course(session, course, kinds, caches, row, changes, baseline):
    name = course.get("name", "")
    _publish(course=name, stage="读取课程")
    course_error = "PARSE_ERROR"
    try:
        encs = fetch_course_encs(session, course)
    except HTTPError:
        # 401/403/429 were already classified by check_login_response. An isolated
        # missing course or unavailable list must not invalidate all other courses.
        course_error = "HTTP_ERROR"
        encs = None
    except (LoginRequired, AccessBlocked, RequestException, TimeoutError, ConnectionError):
        raise
    except Exception:
        encs = None

    for kind in kinds:
        _publish(stage="获取" + LABELS[kind])
        cache = caches[kind]
        key = _course_key(course)
        previous = [item for item in cache["items"] if _course_key(item) == key]
        last = row.get(kind, {})
        reason = ""
        error_code = course_error
        token = (encs or {}).get("work" if kind == "homework" else "exam")
        if not token:
            reason = "无法读取课程信息" if encs is None else "缺少访问参数"
        else:
            try:
                if kind == "homework":
                    items = fetch_homework(course, session=session, work_enc=token)
                else:
                    items = fetch_exam(course, session=session, exam_enc=token)
                    _add_task_progress(session, course, encs, items, previous)
            except HTTPError:
                error_code = "HTTP_ERROR"
                reason = "学习通列表暂时不可用，请稍后重试"
            except (LoginRequired, AccessBlocked, RequestException, TimeoutError, ConnectionError):
                raise
            except ValueError:
                reason = "列表结构异常，无法确认任务数量"
            except Exception as exc:
                app.logger.warning("Refresh %s failed (%s)", kind, type(exc).__name__)
                reason = "解析失败，请稍后重试"
        if reason:
            row[kind] = dict(ok=False, code=error_code, error=reason, count=len(previous),
                             updatedAt=last.get("updatedAt"), initialized=last.get("initialized", False))
            continue
        stamp = datetime.now().isoformat(timespec="seconds")
        if last.get("initialized") or (baseline and not last):
            changes.extend(compare_tasks(kind, previous, items, course, stamp))
        cache["items"] = _merge_course_items(cache["items"], course, items)
        row[kind] = dict(ok=True, updatedAt=stamp, count=len(items), initialized=True)


def _refresh_data(session, retry):
    started = time.monotonic()
    courses, failure = _course_access(session)
    if failure:
        response, status = failure
        return response.get_json(), status

    courses = list(courses)
    saved = _load_cache("courses")
    caches = {kind: _load_cache(kind) for kind in LABELS}
    previous_rows = {_course_key(row): row for row in saved.get("sync", [])}
    active = {_course_key(course): course for course in courses}
    old_keys = {_course_key(course) for course in saved.get("courses", [])}
    # A truncated course list must not silently discard cached classes.
    missing = old_keys - active.keys()
    if missing and not old_keys.intersection(active):
        return dict(ok=False, code="COURSES_MISSING",
                    error=f"正在学课程列表缺少原有的 {len(missing)} 门课程，已保留缓存。请核对课程或账号后重新刷新。"), 502
    for cache in caches.values():
        cache.setdefault("items", [])
    for course in saved.get("courses", []):
        key = _course_key(course)
        if key not in missing:
            continue
        row = previous_rows.setdefault(key, dict(courseId=key[0], classId=key[1], name=course.get("name", "")))
        for kind, cache in caches.items():
            last = row.get(kind, {})
            count = sum(_course_key(item) == key for item in cache["items"])
            row[kind] = dict(ok=False, error="未在正在学列表中找到该课", count=count,
                             initialized=last.get("initialized", True),
                             updatedAt=last.get("updatedAt", cache.get("updatedAt")))
        if not retry:
            courses.append(course)
    plan = []
    for key, course in active.items():
        row = previous_rows.get(key, {})
        kinds = [kind for kind in LABELS if not retry or row.get(kind, {}).get("ok") is False]
        if kinds:
            plan.append((course, kinds))
    if not plan:
        reason = "未在正在学列表中找到原课程，已保留缓存。" if missing else "没有可重试的失败项，请刷新全部数据。"
        return dict(ok=False, error=reason), 400

    changes = []
    _publish(total=len(plan))
    for index, (course, kinds) in enumerate(plan):
        key = _course_key(course)
        row = previous_rows.setdefault(key, dict(courseId=key[0], classId=key[1]))
        row["name"] = course.get("name", "")
        for kind in kinds:
            cache = caches[kind]
            if kind not in row and key in old_keys and cache.get("updatedAt"):
                row[kind] = dict(initialized=True, updatedAt=None if cache.get("partial") else cache["updatedAt"])
        _sync_course(session, course, kinds, caches, row, changes, bool(saved.get("updatedAt")))
        _publish(done=index + 1)
        if index + 1 < len(plan):
            time.sleep(0.3)

    _publish(stage="保存结果", course="")
    rows = list(previous_rows.values())
    errors = [f"{row['name']} · {label}：{row[kind]['error']}"
              for row in rows for kind, label in LABELS.items() if row.get(kind, {}).get("error")]
    timestamp = datetime.now().isoformat()
    elapsed = round(time.monotonic() - started, 1)
    summary = {group: sum(event["type"] == group for event in changes)
               for group in ("new", "status", "deadline")}
    report = dict(sync=rows, elapsed=elapsed, retry=retry, summary=summary,
                  requestCount=_request_count(session),
                  changes=(changes[::-1] + saved.get("changes", []))[:100])
    metadata = dict(updatedAt=timestamp, partial=bool(errors), errors=errors)
    for kind, cache in caches.items():
        success_times = [row[kind]["updatedAt"] for row in rows if row[kind].get("updatedAt")]
        last_success = max(success_times, default=cache.get("updatedAt"))
        _save_cache(kind, dict(items=cache["items"], partial=bool(errors), errors=errors, updatedAt=last_success))
    _save_cache("courses", dict(courses=saved["courses"] if retry else courses, **metadata, **report))
    return dict(ok=True, courseCount=len(plan), homeworkCount=len(caches["homework"]["items"]),
                examCount=len(caches["exam"]["items"]), summary=summary, **metadata), 200


def _run_refresh(retry, started):
    result, status = dict(ok=False, code="FAILED", error="刷新失败，请检查服务和本地存储后重试。"), 500
    retry_after = 0
    session = None
    try:
        with app.app_context():
            session = build_session()
            try:
                result, status = _refresh_data(session, retry)
            finally:
                session.close()
    except AccessBlocked as exc:
        result, status = _blocked_result(exc)
        retry_after = exc.retry_after
    except LoginRequired:
        result, status = dict(ok=False, code="LOGIN_REQUIRED", loginValid=False,
                              error="学习通登录态已失效或不完整，请重新登录学习通并更新 Cookie。"), 401
    except (RequestException, TimeoutError, ConnectionError):
        result, status = dict(ok=False, code="NETWORK_ERROR", error=refresh_guard.MESSAGES["NETWORK_ERROR"]), 502
    except Exception as exc:
        app.logger.error("Refresh failed (%s)", type(exc).__name__)
    finally:
        try:
            result["requestCount"] = _request_count(session)
            state = refresh_guard.finish(started, result, result["requestCount"], retry, retry_after)
            with _PROGRESS_LOCK:
                state["courseCount"] = _progress.get("done", 0)
            try:
                _store_guard(state)
            except OSError:
                app.logger.error("Cannot persist refresh protection state")
                result = dict(ok=False, code="STATE_ERROR", error=refresh_guard.MESSAGES["STATE_ERROR"])
                status = 503
            result["guard"] = _guard_state()
            _publish(running=False, result=result, stage="完成" if result["ok"] else "失败", course="")
        finally:
            _REFRESH_LOCK.release()
    return result, status


@app.post("/api/refresh")
def api_refresh():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(ok=False, error="刷新参数无效"), 400
    retry = data.get("retry") is True
    recheck = data.get("recheck") is True
    if not _REFRESH_LOCK.acquire(blocking=False):
        with _PROGRESS_LOCK:
            if _progress["running"]:
                return jsonify(ok=False, code="REFRESH_RUNNING", jobId=_progress["jobId"],
                               error="已有刷新任务正在执行，请稍后再试"), 409
        return jsonify(ok=False, code="BUSY", error="服务正在处理其他请求，请稍后再试。"), 409

    # Validate and reserve the slot under the same lock. Only the worker releases it after dispatch.
    dispatched = False
    try:
        state = _guard_state()
        rejection = refresh_guard.refusal(state, retry=retry, recheck=recheck)
        if rejection:
            return _refusal(state, rejection, retry)
        if retry and not any(row.get(kind, {}).get("ok") is False
                             for row in _load_cache("courses").get("sync", []) for kind in LABELS):
            return jsonify(ok=False, error="没有可重试的失败项，请刷新全部数据。"), 400
        started = refresh_guard.now()
        try:
            _store_guard(refresh_guard.begin(state, started, retry))
        except OSError:
            return jsonify(ok=False, code="STATE_ERROR", error=refresh_guard.MESSAGES["STATE_ERROR"]), 503
        job_id = uuid.uuid4().hex
        _publish(jobId=job_id, running=True, stage="验证登录并读取课程", done=0, total=0, course="", result=None)
        if data.get("background") is True:
            try:
                threading.Thread(target=_run_refresh, args=(retry, started), daemon=True).start()
            except RuntimeError:
                _publish(running=False, result=dict(ok=False, error="无法启动刷新任务"))
                return jsonify(ok=False, error="无法启动刷新任务"), 503
            dispatched = True
            return jsonify(ok=True, jobId=job_id), 202
        dispatched = True
    finally:
        if not dispatched:
            _REFRESH_LOCK.release()

    # Preserve synchronous clients.
    result, status = _run_refresh(retry, started)
    response = jsonify(result)
    if status == 429:
        response.headers["Retry-After"] = str(result["guard"]["remaining"])
    return response, status


@app.route("/api/meta", methods=["GET"])
def api_meta():
    def metadata(name: str) -> dict:
        cache = _load_cache(name)
        return {
            "updatedAt": cache.get("updatedAt"),
            "partial": bool(cache.get("partial")),
            "errors": cache.get("errors", []),
        }

    courses = _load_cache("courses")
    homework = metadata("homework")
    exam = metadata("exam")
    return jsonify(
        {
            "guard": _guard_state(),
            "requestCount": courses.get("requestCount"),
            "coursesUpdatedAt": courses.get("updatedAt"),
            "sync": courses.get("sync", []),
            "changes": courses.get("changes", []),
            "summary": courses.get("summary", {}),
            "retry": courses.get("retry", False),
            "elapsed": courses.get("elapsed"),
            "homeworkUpdatedAt": homework["updatedAt"],
            "examUpdatedAt": exam["updatedAt"],
            "partial": homework["partial"] or exam["partial"],
            "errors": list(dict.fromkeys(homework["errors"] + exam["errors"])),
        }
    )


def main():
    try:
        with socket.socket() as probe:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", APP_PORT))
    except OSError as exc:
        raise SystemExit(f"Cannot listen on {LOCAL_URL}: port busy or unavailable ({exc})") from exc
    print(f"Mode: {SETTINGS['mode']} | App: {LOCAL_URL} | Entry: {BROWSER_URL}")
    if SETTINGS["open_browser"]:
        browser_timer = threading.Timer(1.0, webbrowser.open, args=(BROWSER_URL,))
        browser_timer.daemon = True
        browser_timer.start()
    app.logger.info("Starting Chaoxing Dashboard on %s", LOCAL_URL)
    app.run(
        host="127.0.0.1",
        port=APP_PORT,
        debug=False,
    )
