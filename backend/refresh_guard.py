"""Time-based limits for the dashboard's single refresh worker."""
import json
import math
from datetime import datetime
from time import time as now

FULL_DELAY = 60
RETRY_DELAY = 30
NETWORK_DELAY = 15
LIMIT_DELAY = 600
MANUAL_CODES = {"CAPTCHA_REQUIRED", "ACCESS_DENIED"}
MESSAGES = {
    "CAPTCHA_REQUIRED": "学习通要求安全验证，请前往官网完成验证后重新检查。",
    "ACCESS_DENIED": "学习通拒绝了访问，请先在官网检查账号和课程权限。",
    "RATE_LIMITED": "学习通暂时限制了访问，请等待倒计时结束。",
    "NETWORK_ERROR": "无法连接学习通，请检查网络后重试。",
    "STATE_ERROR": "无法读写刷新保护记录，请检查 data 目录后重试。",
}


def timestamp(value):
    return datetime.fromtimestamp(value).isoformat(timespec="seconds")


def begin(previous, started, retry):
    # Reserve a short cooldown before any remote I/O, including after a restart.
    return dict(startedAt=timestamp(started), retry=retry,
                code=previous["code"] if previous["manual"] else "INTERRUPTED",
                manual=previous["manual"], nextAllowedAt=started + FULL_DELAY,
                retryAllowedAt=started + FULL_DELAY)


def finish(started, result, count, retry=False, retry_after=0):
    ended = now()
    if result["ok"]:
        code = "PARTIAL" if result.get("partial") else "OK"
    else:
        code = result.get("code", "FAILED")
    if code == "RATE_LIMITED":
        delay = max(LIMIT_DELAY, retry_after)
    elif code in MANUAL_CODES or code in {"NETWORK_ERROR", "SELECTION_CANCELLED", "SELECTION_REQUIRED"}:
        delay = max(NETWORK_DELAY, retry_after)
    elif code == "LOGIN_REQUIRED":
        delay = 0  # The existing Cookie replacement flow can proceed immediately.
    else:
        delay = FULL_DELAY
    return dict(code=code, manual=code in MANUAL_CODES, retry=retry,
                startedAt=timestamp(started), finishedAt=timestamp(ended),
                elapsed=round(max(0, ended - started), 1), requestCount=count,
                nextAllowedAt=ended + delay,
                retryAllowedAt=ended + (RETRY_DELAY if code == "PARTIAL" else delay))


def status(path):
    """Read on demand so cooldowns survive restarts and all tabs see the same deadlines."""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        current = now()
        if not isinstance(state, dict) or not isinstance(state["code"], str):
            raise ValueError
        if state["manual"] is not (state["code"] in MANUAL_CODES):
            raise ValueError
        # Never expose arbitrary fields from a file on disk through the status endpoints.
        fields = ("code", "manual", "startedAt", "finishedAt", "elapsed", "requestCount",
                  "courseCount", "retry", "nextAllowedAt", "retryAllowedAt")
        info = {key: state[key] for key in fields if key in state}
        info["remaining"] = max(0, math.ceil(state["nextAllowedAt"] - current))
        info["retryRemaining"] = max(0, math.ceil(state["retryAllowedAt"] - current))
        return info
    except FileNotFoundError:
        return dict(code="READY", manual=False, remaining=0, retryRemaining=0)
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return dict(code="STATE_ERROR", manual=False, remaining=0, retryRemaining=0)


def refusal(state, *, retry=False, recheck=False):
    """Called inside the lock before starting a worker. No request can force a cooldown reset."""
    code = state["code"]
    if code == "STATE_ERROR":
        return code, MESSAGES[code], 503
    if recheck and (retry or not state["manual"]):
        return "INVALID_RECHECK", "当前没有待确认的访问限制。", 409
    if state["manual"] and not recheck:
        return code, MESSAGES[code], 409
    seconds = state["retryRemaining" if retry else "remaining"]
    if seconds:
        if code == "RATE_LIMITED":
            return code, MESSAGES[code], 429
        return "COOLDOWN", f"请在 {seconds} 秒后再试。", 429
    return None
