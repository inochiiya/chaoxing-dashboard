"""Offline checks for upstream challenges, limits and request accounting."""

import unittest
from email.utils import formatdate
from unittest.mock import Mock, patch

import requests

from backend.crawler.auth import AccessBlocked, LoginRequired, build_session, check_login_response, verify_login
from backend.crawler.common import fetch_course_encs, iter_list_pages
from backend.crawler.courses import fetch_courses
from backend.crawler.exam import fetch_exam
from backend.crawler.homework import fetch_homework

COURSE = {"courseId": "1", "classId": "2"}
URL = "https://example.invalid/list"


def response(html="", status=200, url=URL):
    result = requests.Response()
    result.status_code = status
    result.url = url
    result.encoding = "utf-8"
    result._content = html.encode()
    result._content_consumed = True
    return result


class CrawlerGuardTests(unittest.TestCase):
    @patch("requests.adapters.HTTPAdapter.send")
    def test_counts_redirects_and_timeouts(self, send):
        first = response(status=302)
        first.headers["Location"] = "/redirect"
        first.request = requests.Request("GET", URL).prepare()
        send.side_effect = [first, response(), requests.Timeout()]
        with build_session("test=fake") as session:
            session.trust_env = False
            self.assertEqual(session.request_count, 0)
            session.get(URL)
            self.assertEqual(session.request_count, 2)
            with self.assertRaises(requests.Timeout):
                next(iter_list_pages(session, URL, {}))
            self.assertEqual(session.request_count, 3)
            self.assertEqual(send.call_count, 3)

    @patch("backend.crawler.auth.time.time", return_value=1700000000.4)
    def test_retry_after_seconds_and_http_dates(self, _now):
        for header, seconds in [
            ("1200", 1200), (formatdate(1700001000, usegmt=True), 1000),
            (formatdate(1600000000, usegmt=True), 0), ("invalid", 0), ("-1", 0),
        ]:
            with self.subTest(header=header):
                denied = response(status=429)
                denied.headers["Retry-After"] = header
                with self.assertRaises(AccessBlocked) as caught:
                    check_login_response(denied)
                self.assertEqual(caught.exception.code, "RATE_LIMITED")
                self.assertEqual(caught.exception.retry_after, seconds)

    def test_status_codes_and_messages(self):
        for reply, code in [
            (response(status=403), "ACCESS_DENIED"),
            (response(status=429), "RATE_LIMITED"),
            (response("访问过于频繁，请稍后重试"), "RATE_LIMITED"),
            (response("请求次数过多"), "RATE_LIMITED"),
            (response("您无权访问本页面"), "ACCESS_DENIED"),
            (response("<h1>访问频繁，请输入验证码</h1>"), "CAPTCHA_REQUIRED"),
            (response("<p>请先完成安全验证</p>"), "CAPTCHA_REQUIRED"),
            (response('<form><input name="captcha"></form>'), "CAPTCHA_REQUIRED"),
        ]:
            with self.subTest(code=code, status=reply.status_code):
                with self.assertRaises(AccessBlocked) as caught:
                    check_login_response(reply)
                self.assertEqual(caught.exception.code, code)
                self.assertEqual(str(caught.exception), code)
        with self.assertRaises(requests.HTTPError):
            check_login_response(response(status=503))

    def test_login_even_with_verification_field(self):
        for reply in [
            response(status=401), response(url="https://passport2.chaoxing.com/login"),
            response('<form><input type="password"><input placeholder="请输入验证码"></form>'),
            response("登录已失效，请重新登录"),
        ]:
            with self.assertRaises(LoginRequired):
                check_login_response(reply)

    def test_normal_content_with_templates_and_task_titles(self):
        login = '<form><input type="password"></form>'
        for page in [
            '<div class="task-list">暂无考试</div><div class="popDiv">请输入验证码</div>',
            '<li class="course" courseid="1" clazzid="2">请求次数过多</li>',
            '<li><p class="overHidden2">请输入验证码</p></li>',
            '<input type="hidden" id="workEnc" value="' + 'a' * 32 + '">请输入验证码',
            '<script>alert("访问频繁")</script><template>请先完成安全验证</template>',
            '<div style="display: none">' + login + '</div>',
            '<aside aria-hidden="true" style="width:20px">' + login + '</aside>',
            '<div hidden><div class="hidden">请输入验证码</div></div>',
        ]:
            with self.subTest(page=page):
                check_login_response(response(page))

    def test_all_crawler_entry_points_stop_at_challenge(self):
        for fetch in [
            lambda s: verify_login(s), lambda s: fetch_courses(session=s),
            lambda s: fetch_course_encs(s, COURSE),
            lambda s: fetch_exam(COURSE, session=s, exam_enc="fake"),
            lambda s: fetch_homework(COURSE, session=s, work_enc="fake"),
        ]:
            s = Mock()
            s.get.return_value = s.post.return_value = response("<form>请完成人机验证</form>")
            with self.assertRaises(AccessBlocked) as caught:
                fetch(s)
            self.assertEqual(caught.exception.code, "CAPTCHA_REQUIRED")
            self.assertEqual(s.post.call_count + s.get.call_count, 1)

    @patch("backend.crawler.common.sleep")
    def test_later_page_limit_ends_pagination(self, _sleep):
        session = Mock()
        session.get.side_effect = [
            response('<script>$("#page").paging({nowPage: 1, pageNum: 3});</script>'),
            response("请稍后重试", 429),
        ]
        with self.assertRaises(AccessBlocked) as caught:
            list(iter_list_pages(session, URL, {}))
        self.assertEqual(caught.exception.code, "RATE_LIMITED")
        self.assertEqual(session.get.call_count, 2)
