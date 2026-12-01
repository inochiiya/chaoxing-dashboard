"""Shared helpers for Chaoxing course pages."""

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

STUCOURSEMIDDLE_URL = "https://mooc1.chaoxing.com/mooc-ans/visit/stucoursemiddle"
ENC_PATTERN = re.compile(r"[a-f0-9]{32}", re.IGNORECASE)


def parse_html(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def node_text(node) -> str:
    return node.get_text(" ", strip=True) if node else ""


def fetch_course_encs(session, course: dict) -> dict[str, str]:
    """Fetch both task tokens with one course-middle request."""
    params = {
        "courseid": course["courseId"],
        "clazzid": course["classId"],
        "vc": 1,
        "cpi": course.get("cpi", ""),
        "ismooc2": 1,
        "v": 2,
    }
    response = session.get(
        STUCOURSEMIDDLE_URL,
        params=params,
        allow_redirects=True,
        timeout=15,
    )
    response.raise_for_status()
    soup = parse_html(response.text)

    def read_value(element_id: str) -> str:
        element = soup.find(id=element_id)
        value = str(element.get("value", "")).strip() if element else ""
        return value if ENC_PATTERN.fullmatch(value) else ""

    return {"work": read_value("workEnc"), "exam": read_value("examEnc")}


def absolute_url(url: str, base: str) -> str:
    return urljoin(base, (url or "").strip())
