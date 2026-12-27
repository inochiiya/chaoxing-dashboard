"""课程列表抓取。

解析「正在学」的课程，返回课程基础信息（含 courseId/classId/cpi）。

主来源：POST https://mooc1.chaoxing.com/visit/courselistdata
返回 HTML，课程卡片结构：
    <li class="course clearfix" courseId="..." clazzId="..." personId="...">
        <a href=".../stucoursemiddle?courseid=...&clazzid=...&vc=1&cpi=...&ismooc2=1&v=2">
            <span class="course-name overHidden2" title="课程名">课程名</span>
        </a>
    </li>
"""

from urllib.parse import parse_qs, urlparse

from .auth import build_session, check_login_response
from .common import node_text, parse_html

COURSELIST_URL = "https://mooc1.chaoxing.com/visit/courselistdata"


def _extract_courses(html: str) -> list[dict]:
    """从课程列表 HTML 中解析课程信息。"""
    courses = []
    seen = set()
    soup = parse_html(html)

    for item in soup.select("li.course"):
        course_id = str(item.get("courseid", "")).strip()
        class_id = str(item.get("clazzid", "")).strip()
        if not course_id.isdigit() or not class_id.isdigit():
            continue
        key = (course_id, class_id)
        if key in seen:
            continue
        seen.add(key)

        name_element = item.select_one(".course-name")
        name = str(name_element.get("title", "")).strip() if name_element else ""
        name = name or node_text(name_element)

        link = item.find("a", href=True)
        query = parse_qs(urlparse(link["href"]).query) if link else {}
        cpi = query.get("cpi", [str(item.get("personid", "")).strip()])[0]

        if not name:
            continue

        courses.append(
            {
                "courseId": course_id,
                "classId": class_id,
                "cpi": cpi,
                "name": name,
                **({"ended": True} if any(node_text(tip) in {"已结束", "课程已结束"}
                                           for tip in item.select(".not-open-tip")) else {}),
            }
        )

    return courses


def fetch_courses(cookie: str = "", session=None) -> list[dict]:
    """抓取正在学的课程列表。"""
    owns_session = session is None
    session = session or build_session(cookie)
    form_data = {
        "courseType": 1,
        "courseFolderId": 0,
        "query": "",
        "superstarClass": 0,
    }
    try:
        resp = session.post(COURSELIST_URL, data=form_data, timeout=15)
        check_login_response(resp)
        return _extract_courses(resp.text)
    finally:
        if owns_session:
            session.close()
