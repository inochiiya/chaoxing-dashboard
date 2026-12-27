"""Read the official student view's chapter task completion rate."""

import math
import re
import time

from requests import RequestException

from .auth import check_login_response
from .common import ENC_PATTERN, parse_html

STUDY_ORIGIN = "https://stat2-ans.chaoxing.com"
REQUIREMENT = re.compile(r"完成\s*(\d{1,3}(?:\.\d+)?)\s*[%％]\s*(?:章节)?任务点\s*(?:后)?(?:才|方)?可参加考试")


def requirement(item):
    if item["status"] not in {"待考", "未开始"}:
        return None
    match = REQUIREMENT.search(item.get("examHint") or "")
    if match:
        percent = float(match[1])
        if 0 < percent <= 100:
            return percent
    return None


def _read(session, path, params, referer=None):
    response = session.get(STUDY_ORIGIN + path, params=params, timeout=(4, 7),
                           allow_redirects=False, headers={"Referer": referer} if referer else None)
    check_login_response(response)
    if response.status_code != 200:
        raise ValueError("Unexpected study statistics response")
    return response


def fetch_task_progress(session, course, tokens):
    keys = ("userId", "enc2", "stuenc")
    if not all(tokens.get(key) for key in keys):
        return None
    params = dict(courseid=course["courseId"], clazzid=course["classId"],
                  cpi=course.get("cpi", ""), ut="s")
    try:
        index = _read(session, "/study-data/index",
                      dict(params, t=int(time.time() * 1000), **{key: tokens[key] for key in keys}))
        field = parse_html(index.text).find("input", id="pEnc")
        token = str(field.get("value", "")) if field else ""
        if not ENC_PATTERN.fullmatch(token):
            return None
        payload = _read(session, "/stat2/study-data/job", dict(params, pEnc=token), index.url).json()
        data = payload.get("data") if isinstance(payload, dict) and payload.get("status") is True else None
        percent = data.get("jobFinishRate") if isinstance(data, dict) else None
        if type(percent) in (float, int) and 0 <= percent <= 100 and math.isfinite(percent):
            return percent
    except (RequestException, ValueError):
        # An unavailable optional statistic never invalidates an otherwise valid exam list.
        # LoginRequired and AccessBlocked deliberately propagate to the refresh guard.
        return None
    return None
