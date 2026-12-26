"""Fetch and parse exams published in a Chaoxing course."""

import csv
import re
import time
from datetime import datetime
from io import StringIO

from .auth import build_session
from .common import absolute_url, fetch_course_encs, iter_list_pages, node_text, parse_html, validate_list

EXAM_LIST_URL = "https://mooc1.chaoxing.com/exam-ans/mooc2/exam/exam-list"


DATE_TIME = r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?[ T]+\d{1,2}:\d{2}(?::\d{2})?"


def _parse_time(value: str) -> str | None:
    match = re.match(DATE_TIME, value.strip())
    if not match:
        return None
    parts = [int(part) for part in re.findall(r"\d+", match[0])]
    try:
        timestamp = datetime(*parts)
    except ValueError:
        return None
    return timestamp.isoformat(" ", timespec="seconds" if timestamp.second else "minutes")


def _exam_times(item, args: list[str]) -> tuple[str | None, str | None]:
    # goTest 的第四个参数是截止时间，其余数字参数不是开考时间。
    end = _parse_time(args[3]) if len(args) > 3 else None
    start = None
    for tag in [item, *item.select("[data-start-time], [data-starttime], [starttime], [name=startTime]")]:
        value = tag.get("data-start-time") or tag.get("data-starttime") or tag.get("starttime")
        if tag.get("name") == "startTime":
            value = tag.get("value")
        start = _parse_time(value or "")
        if start:
            break

    # 只读取明确标注的时间，排除考试标题中的日期和普通提示中的发布时间。
    title = item.select_one("p.overHidden2")
    texts = [" ".join(s.strip() for s in item.find_all(string=True) if title not in s.parents)]
    for tag in [item, *item.select("[title], [aria-label]")]:
        if tag is not title:
            texts.extend(tag[attr] for attr in ("title", "aria-label") if tag.has_attr(attr))
    for text in texts:
        period = re.search(rf"考试时间\s*[:：]?\s*({DATE_TIME})\s*(?:至|到|[-~～—])\s*({DATE_TIME})", text)
        if period:
            start = start or _parse_time(period[1])
            end = end or _parse_time(period[2])
        opening = re.search(rf"(?:开考|开始)(?:时间)?\s*[:：]?\s*({DATE_TIME})", text)
        closing = re.search(rf"(?:截止|结束)(?:时间)?\s*[:：]?\s*({DATE_TIME})", text)
        if opening:
            start = start or _parse_time(opening[1])
        if closing:
            end = end or _parse_time(closing[1])
    if start and end and datetime.fromisoformat(start) >= datetime.fromisoformat(end):
        start = None
    return start, end


def _classify_status(
    status_text: str,
    end_time: str | None,
    now: datetime | None = None,
    start_time: str | None = None,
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
    now = now or datetime.now()
    end = _parse_time(end_time or "")
    start = _parse_time(start_time or "")
    if end and datetime.fromisoformat(end) <= now:
        return "已过期"
    if start:
        if datetime.fromisoformat(start) > now:
            return "未开始"
    elif any(label in text for label in ("未开始", "未开考", "尚未开放")):
        return "未开始"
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
        start_time, end_time = _exam_times(item, args)

        if not exam_id:
            answer_element = item.find(attrs={"onclick": re.compile(r"viewExamAnswer\s*\(")})
            answer_args = _javascript_args(
                str(answer_element.get("onclick", "")) if answer_element else "",
                "viewExamAnswer",
            )
            exam_id = answer_args[0].strip() if answer_args else ""

        title = node_text(title_element)
        key = (exam_id,) if exam_id else (title, start_time, end_time)
        if not title or key in seen:
            continue
        seen.add(key)

        raw_status = node_text(item.select_one("p.status"))
        status = _classify_status(raw_status, end_time, now, start_time)
        tip = item.select_one(".span_tip")
        hint = (tip.get("title") or node_text(tip)).strip() if tip else ""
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
                "startTime": start_time,
                "examHint": hint if "参加考试" in hint else "",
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
            validate_list(html, items, "考试")
            if page > 1 and (not exams or not items):
                raise ValueError("学习通考试分页缺少可读取的记录")
            for item in items:
                key = (item["examId"],) if item["examId"] else (item["title"], item["startTime"], item["endTime"])
                exams.setdefault(key, item)
        return list(exams.values())
    finally:
        if owns_session:
            session.close()
