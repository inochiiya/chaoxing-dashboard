"""Fetch and parse homework published in a Chaoxing course."""

import re
import time
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

from .auth import build_session
from .common import absolute_url, fetch_course_encs, iter_list_pages, node_text, parse_html, validate_list

WORK_LIST_URL = "https://mooc1.chaoxing.com/mooc-ans/mooc2/work/list"


def _parse_relative_time(text: str, now: datetime) -> str | None:
    """Convert a displayed remaining duration into an estimated deadline."""
    text = re.sub(r"\s+", "", text or "")
    patterns = (
        (r"剩余(\d+)天(\d+)小时(\d+)分钟", ("days", "hours", "minutes")),
        (r"剩余(\d+)天(\d+)小时", ("days", "hours")),
        (r"剩余(\d+)小时(\d+)分钟", ("hours", "minutes")),
        (r"剩余(\d+)分钟", ("minutes",)),
        (r"剩余(\d+)天", ("days",)),
        (r"剩余(\d+)小时", ("hours",)),
        (r"剩余(\d+)秒", ("seconds",)),
        (r"剩余(\d+)天(\d+)分钟", ("days", "minutes")),
    )
    for pattern, units in patterns:
        match = re.fullmatch(pattern, text)
        if not match:
            continue
        duration = {unit: int(value) for unit, value in zip(units, match.groups())}
        return (now + timedelta(**duration)).strftime("%Y-%m-%d %H:%M")
    return None


def _classify_status(
    status_text: str,
    end_time: str | None = None,
    now: datetime | None = None,
) -> str:
    text = (status_text or "").strip()
    submitted = (
        "已完成",
        "已交",
        "已提交",
        "已批改",
        "已批阅",
        "待批阅",
        "待批改",
        "待互评",
        "已互评",
    )
    if any(value in text for value in submitted):
        return "已交"
    if any(value in text for value in ("已过期", "已截止", "已结束")):
        return "已过期"
    if end_time:
        try:
            deadline = datetime.strptime(end_time, "%Y-%m-%d %H:%M")
            if deadline < (now or datetime.now()):
                return "已过期"
        except ValueError:
            pass
    return "待交"


def _extract_works(html: str, course: dict, now: datetime) -> list[dict]:
    works = []
    seen = set()
    soup = parse_html(html)

    for item in soup.find_all("li"):
        onclick = str(item.get("onclick", ""))
        if "goTask" not in onclick:
            continue

        task_url = absolute_url(str(item.get("data", "")), WORK_LIST_URL)
        work_id = parse_qs(urlparse(task_url).query).get("workId", [""])[0]
        if not work_id or work_id in seen:
            continue
        seen.add(work_id)

        aria_label = str(item.get("aria-label", ""))
        title = node_text(item.select_one("p.overHidden2"))
        if not title and aria_label:
            title = aria_label.split(";", 1)[0].strip()

        raw_status = node_text(item.select_one("p.status"))
        if not raw_status and ";" in aria_label:
            raw_status = aria_label.rsplit(";", 1)[-1].strip()

        time_element = item.select_one(".time")
        raw_time = node_text(time_element)
        end_time = _parse_relative_time(raw_time, now)
        status = _classify_status(f"{raw_status} {raw_time}", end_time, now)
        # The real homework list uses a grey icon for closed tasks.
        # Submitted tasks may also be grey, so submission takes precedence.
        closed_marker = bool(
            item.select_one(".work-icon.icon-zy-g")
            or item.select_one(".time.over")
        )
        if status == "待交" and closed_marker:
            status = "已过期"
        deadline_expired = status == "已过期"

        works.append(
            {
                "workId": work_id,
                "title": title or f"作业 {work_id}",
                "courseId": course["courseId"],
                "classId": course["classId"],
                "courseName": course.get("name", ""),
                "status": status,
                "rawStatus": raw_status,
                "rawTime": raw_time,
                "deadlineExpired": deadline_expired,
                "endTime": end_time,
                "endTimeEstimated": bool(end_time),
                "url": task_url,
            }
        )

    return works


def fetch_homework(
    course: dict,
    cookie: str = "",
    session=None,
    work_enc: str | None = None,
) -> list[dict]:
    """Fetch one course's homework list, reusing a caller-provided session/token."""
    owns_session = session is None
    session = session or build_session(cookie)
    try:
        now = datetime.now()
        if work_enc is None:
            work_enc = fetch_course_encs(session, course)["work"]
        if not work_enc:
            return []

        params = {
            "courseId": course["courseId"],
            "classId": course["classId"],
            "cpi": course.get("cpi", ""),
            "ut": "s",
            "enc": work_enc,
            "t": str(int(time.time() * 1000)),
            "stuenc": work_enc,
            "isdisplaytable": 2,
        }
        works = {}
        for page, html in enumerate(iter_list_pages(session, WORK_LIST_URL, params), start=1):
            items = _extract_works(html, course, now)
            validate_list(html, items, "作业")
            if page > 1 and (not works or not items):
                raise ValueError("学习通作业分页缺少可读取的记录")
            for item in items:
                works.setdefault(item["workId"], item)
        return list(works.values())
    finally:
        if owns_session:
            session.close()
