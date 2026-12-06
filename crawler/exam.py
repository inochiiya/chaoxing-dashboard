"""Fetch and parse exams published in a Chaoxing course."""

import csv
import re
import time
from datetime import datetime
from io import StringIO

from .auth import build_session
from .common import absolute_url, fetch_course_encs, iter_list_pages, node_text, parse_html

EXAM_LIST_URL = "https://mooc1.chaoxing.com/exam-ans/mooc2/exam/exam-list"


def _parse_end_time(value: str) -> str | None:
    if not value:
        return None
    match = re.match(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2})", value.strip())
    return match.group(1) if match else None


def _classify_status(
    status_text: str,
    end_time: str | None,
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
    )
    if any(value in text for value in submitted):
        return "已交"
    if any(value in text for value in ("已过期", "已结束", "已截止", "缺考", "未参加")):
        return "已过期"
    if end_time:
        try:
            deadline = datetime.strptime(end_time, "%Y-%m-%d %H:%M")
            if deadline < (now or datetime.now()):
                return "已过期"
        except ValueError:
            pass
    return "待考"


def _javascript_args(onclick: str, function_name: str) -> list[str]:
    match = re.search(rf"{re.escape(function_name)}\((.*?)\)\s*;?", onclick, re.DOTALL)
    if not match:
        return []
    try:
        return next(
            csv.reader(
                StringIO(match.group(1)),
                delimiter=",",
                quotechar="'",
                skipinitialspace=True,
            )
        )
    except (csv.Error, StopIteration):
        return []


def _extract_exams(html: str, course: dict, now: datetime | None = None) -> list[dict]:
    exams = []
    seen = set()
    soup = parse_html(html)
    now = now or datetime.now()

    for item in soup.find_all("li"):
        title_element = item.select_one("p.overHidden2")
        if not title_element:
            continue

        action_element = item.find(attrs={"onclick": re.compile(r"goTest\s*\(")})
        onclick = str(action_element.get("onclick", "")) if action_element else ""
        args = _javascript_args(onclick, "goTest")
        exam_id = args[1].strip() if len(args) > 1 else ""
        end_time = _parse_end_time(args[3]) if len(args) > 3 else None

        if not exam_id:
            answer_element = item.find(attrs={"onclick": re.compile(r"viewExamAnswer\s*\(")})
            answer_args = _javascript_args(
                str(answer_element.get("onclick", "")) if answer_element else "",
                "viewExamAnswer",
            )
            exam_id = answer_args[0].strip() if answer_args else ""

        title = node_text(title_element)
        key = (exam_id,) if exam_id else (title, end_time)
        if not title or key in seen:
            continue
        seen.add(key)

        raw_status = node_text(item.select_one("p.status"))
        status = _classify_status(raw_status, end_time, now)
        link = item.find("a", href=True)
        list_url = (
            f"{EXAM_LIST_URL}?courseid={course['courseId']}"
            f"&clazzid={course['classId']}&cpi={course.get('cpi', '')}"
        )
        candidate_url = absolute_url(link["href"], EXAM_LIST_URL) if link else ""
        target_url = candidate_url if candidate_url.startswith(("http://", "https://")) else list_url

        exams.append(
            {
                "examId": exam_id,
                "title": title,
                "courseId": course["courseId"],
                "classId": course["classId"],
                "courseName": course.get("name", ""),
                "status": status,
                "rawStatus": raw_status,
                "endTime": end_time,
                "endTimeEstimated": False,
                "url": target_url,
            }
        )

    return exams


def fetch_exam(
    course: dict,
    cookie: str = "",
    session=None,
    exam_enc: str | None = None,
) -> list[dict]:
    """Fetch one course's exam list, reusing a caller-provided session/token."""
    owns_session = session is None
    session = session or build_session(cookie)
    try:
        if exam_enc is None:
            exam_enc = fetch_course_encs(session, course)["exam"]
        if not exam_enc:
            return []

        params = {
            "courseid": course["courseId"],
            "clazzid": course["classId"],
            "cpi": course.get("cpi", ""),
            "enc": exam_enc,
            "t": str(int(time.time() * 1000)),
        }
        now = datetime.now()
        exams = {}
        for page, html in enumerate(iter_list_pages(session, EXAM_LIST_URL, params), start=1):
            items = _extract_exams(html, course, now)
            if page > 1 and (not exams or not items):
                raise ValueError("学习通考试分页缺少可读取的记录")
            for item in items:
                key = (item["examId"],) if item["examId"] else (item["title"], item["endTime"])
                exams.setdefault(key, item)
        return list(exams.values())
    finally:
        if owns_session:
            session.close()
