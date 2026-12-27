"""Shared helpers for Chaoxing course pages."""

import re
from time import sleep
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .auth import check_login_response

STUCOURSEMIDDLE_URL = "https://mooc1.chaoxing.com/mooc-ans/visit/stucoursemiddle"
ENC_PATTERN = re.compile(r"[a-f0-9]{32}", re.IGNORECASE)
PAGER_PATTERN = re.compile(r"""\$\(\s*["']#page["']\s*\)\s*\.paging\s*\(\s*\{([^{}]*)""")


def parse_html(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def node_text(node) -> str:
    return node.get_text(" ", strip=True) if node else ""


def iter_list_pages(session, url: str, params: dict):
    """Fetch each page of a Chaoxing student task list in order."""
    page = 1
    total_pages = 1
    while page <= total_pages:
        page_params = params if page == 1 else {**params, "pageNum": page}
        response = session.get(url, params=page_params, timeout=15)
        check_login_response(response)
        pager = PAGER_PATTERN.search(response.text)
        if pager:
            current = re.search(r"\bnowPage\s*:\s*(\d+)", pager[1])
            total = re.search(r"\bpageNum\s*:\s*(\d+)", pager[1])
            if not current or not total or int(current[1]) != page or int(total[1]) < page:
                raise ValueError(f"学习通返回了无效的分页信息（第 {page} 页）")
            if page > 1 and int(total[1]) != total_pages:
                raise ValueError("学习通列表页数在刷新期间发生变化，请重新刷新")
            total_pages = int(total[1])
        elif page > 1:
            raise ValueError(f"学习通未返回预期的第 {page} 页")
        yield response.text
        page += 1
        if page <= total_pages:
            sleep(0.3)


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
    check_login_response(response)
    soup = parse_html(response.text)

    def read_value(element_id: str) -> str:
        element = soup.find(id=element_id)
        value = str(element.get("value", "")).strip() if element else ""
        return value if ENC_PATTERN.fullmatch(value) else ""

    tokens = {"work": read_value("workEnc"), "exam": read_value("examEnc")}
    user = soup.find("input", id="userId")
    user_id = str(user.get("value", "")).strip() if user else ""
    enc2, stuenc = read_value("enc2"), read_value("enc")
    if user_id.isascii() and user_id.isdecimal() and enc2 and stuenc:
        tokens.update(userId=user_id, enc2=enc2, stuenc=stuenc)
    return tokens


def absolute_url(url: str, base: str) -> str:
    return urljoin(base, (url or "").strip())


class InvalidList(ValueError):
    """A successful HTTP response was not a recognizable task list."""


def validate_list(html: str, items: list, label: str) -> None:
    """Never accept an unknown page as an authoritative empty list."""
    if items:
        return
    soup = parse_html(html)
    # 考试页面在列表之外预加载了验证码弹窗，即使该课程没有考试。
    listing = soup.select_one(".task-list") or soup
    text = re.sub(r"\s+", "", node_text(listing))
    empty = re.search(
        rf"(?:暂无|还没有|没有|未发布|无)(?:任何|相关|可用的|可参加的|已发布的|待完成的|新的|发布的|发布|布置的|布置)?{label}"
        r"|暂无数据|暂无内容",
        text,
    )
    if (not empty or re.search(r"异常|错误|加载失败|验证码|登录后", text)
            or soup.select_one("li p.overHidden2, li[onclick*=goTask], [onclick*=goTest]")):
        raise InvalidList(f"无法确认{label}列表为空")
