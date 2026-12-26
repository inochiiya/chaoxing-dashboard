import unittest
from datetime import datetime
from unittest.mock import Mock, patch

import requests

from backend.crawler.auth import LoginRequired, build_session
from backend.crawler.courses import _extract_courses, fetch_courses
from backend.crawler.exam import _classify_status as classify_exam
from backend.crawler.exam import _extract_exams, fetch_exam
from backend.crawler.homework import _extract_works, fetch_homework


COURSE = {
    "courseId": "100",
    "classId": "200",
    "cpi": "300",
    "name": "测试课程",
}


class AuthTests(unittest.TestCase):
    def test_cookie_is_not_duplicated_across_domains(self):
        session = build_session("uid=123; token=abc")
        request = requests.Request("GET", "https://mooc1.chaoxing.com/example")
        header = session.prepare_request(request).headers["Cookie"]

        self.assertEqual(header.count("uid=123"), 1)
        self.assertEqual(header.count("token=abc"), 1)


class CourseParserTests(unittest.TestCase):
    def test_course_list_detects_login_even_after_successful_redirect(self):
        for url, html in [
            ("https://passport2.chaoxing.com/", "<html>登录</html>"),
            ("https://mooc1.chaoxing.com/visit/courselistdata", '<form><input type="password"></form>'),
        ]:
            session = Mock()
            session.post.return_value = Mock(url=url, status_code=200, text=html)
            with self.assertRaises(LoginRequired):
                fetch_courses(session=session)

    def test_login_redirect_is_not_an_empty_task_list(self):
        session = Mock()
        session.get.return_value = Mock(url="https://passport2.chaoxing.com/login", status_code=200)
        with self.assertRaises(LoginRequired):
            fetch_exam(COURSE, session=session, exam_enc="test")

    def test_parses_course_without_relying_on_attribute_order(self):
        html = """
        <li clazzId="200" class="clearfix course" personId="300" courseId="100">
          <a href="/visit/stucoursemiddle?clazzid=200&amp;cpi=300&amp;courseid=100">
            <span title="Web &amp; API" class="overHidden2 course-name">Web &amp; API</span>
          </a>
        </li>
        """

        self.assertEqual(
            _extract_courses(html),
            [{"courseId": "100", "classId": "200", "cpi": "300", "name": "Web & API"}],
        )


class HomeworkParserTests(unittest.TestCase):
    def test_unsubmitted_without_deadline_stays_pending(self):
        html = """
        <li data="/task?workId=11" onclick="goTask(this);">
          <p class="overHidden2">旧作业</p><p class="status">未交</p>
        </li>
        """
        item = _extract_works(html, COURSE, datetime(2026, 11, 27))[0]
        self.assertEqual(item["status"], "待交")
        self.assertIsNone(item["endTime"])

    def test_expired_class_without_time_text(self):
        html = """
        <li data="/task?workId=12" onclick="goTask(this);">
          <p class="overHidden2">旧作业</p><p class="status">未交</p>
          <div class="time over"></div>
        </li>
        """
        item = _extract_works(html, COURSE, datetime(2026, 11, 27))[0]
        self.assertEqual(item["status"], "已过期")
        self.assertIsNone(item["endTime"])

    def test_icons_distinguish_closed_homework_from_unlimited_homework(self):
        html = """
        <li data="/task?workId=13" onclick="goTask(this);">
          <div class="tag work-icon icon-zy"></div>
          <p class="overHidden2">无截止作业</p><p class="status fl">未交</p>
        </li>
        <li data="/task?workId=14" onclick="goTask(this);">
          <div class="tag work-icon icon-zy-g"></div>
          <p class="overHidden2">过期作业</p><p class="status fl">未交</p>
        </li>
        <li data="/task?workId=15" onclick="goTask(this);">
          <div class="tag work-icon icon-zy-g"></div>
          <p class="overHidden2">已完成作业</p><p class="status fl">待批阅</p>
        </li>
        """
        items = _extract_works(html, COURSE, datetime(2026, 11, 27))
        self.assertEqual([item["status"] for item in items], ["待交", "已过期", "已交"])
        self.assertEqual([item["deadlineExpired"] for item in items], [False, True, False])
        self.assertIsNone(items[1]["endTime"])

    def test_parses_task_and_marks_deadline_as_estimated(self):
        html = """
        <li aria-label="第一章 ; 未交" data="/mooc-ans/mooc2/work/task?workId=9&amp;answerId=0"
            onclick="goTask(this);">
          <p class="fl overHidden2">第一章</p>
          <p class="fl status">未交</p>
          <div class="notOver time">剩余1天2小时3分钟</div>
        </li>
        """

        items = _extract_works(html, COURSE, datetime(2026, 11, 27, 10, 0))

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["workId"], "9")
        self.assertEqual(items[0]["status"], "待交")
        self.assertEqual(items[0]["endTime"], "2026-11-28 12:03")
        self.assertTrue(items[0]["endTimeEstimated"])

    def test_uses_expired_time_text_when_no_deadline_exists(self):
        html = """
        <li data="https://example.test/task?workId=10" onclick="goTask(this);">
          <p class="overHidden2">旧作业</p><p class="status">未交</p>
          <div class="time over">已截止</div>
        </li>
        """

        item = _extract_works(html, COURSE, datetime(2026, 11, 27))[0]
        self.assertEqual(item["status"], "已过期")


class ExamParserTests(unittest.TestCase):
    def test_missing_deadline_for_unsubmitted_exam(self):
        self.assertEqual(classify_exam("待做", None), "待考")
        self.assertEqual(classify_exam("缺考", None), "已过期")
        self.assertEqual(classify_exam("未开始", None), "未开始")
        self.assertEqual(classify_exam("待批阅", None), "已交")

    def test_pending_review_is_submitted(self):
        self.assertEqual(classify_exam("待批阅", None), "已交")

    def test_unopened_exam_without_start_preserves_hint_and_exact_deadline(self):
        html = """
        <li><div onclick="goTest('1', 2, 0, '2026-12-01 23:59:59.0', 123, 0, 'abc', 0)">
          <p class="overHidden2">开考时间 2026-11-30 09:00</p><p class="status">未开始</p>
          <div class="span_tip" title="完成60%任务点可参加考试"></div>
        </div></li>
        """
        item, = _extract_exams(html, COURSE, datetime(2026, 12, 1, 23, 59))
        self.assertIsNone(item["startTime"])
        self.assertEqual(item["status"], "未开始")
        self.assertEqual(item["endTime"], "2026-12-01 23:59:59")
        self.assertEqual(item["examHint"], "完成60%任务点可参加考试")

    def test_exam_window_transitions_and_submitted_priority(self):
        html = """
        <li><p class="overHidden2">测验</p><p class="status">未开始</p>
        <span>考试时间：2026年12月1日 09:00 至 2026年12月1日 10:00</span></li>
        """
        for hour, expected in [(8, "未开始"), (9, "待考"), (10, "已过期")]:
            item, = _extract_exams(html, COURSE, datetime(2026, 12, 1, hour))
            self.assertEqual(item["startTime"], "2026-12-01 09:00")
            self.assertEqual(item["endTime"], "2026-12-01 10:00")
            self.assertEqual(item["status"], expected)
        item, = _extract_exams(html.replace("未开始", "已完成"), COURSE, datetime(2026, 12, 2))
        self.assertEqual(item["status"], "已交")

    def test_explicit_start_fields_and_invalid_dates(self):
        for field, expected in [
            ('data-start-time="2026-12-01T09:00"', "2026-12-01 09:00"),
            ('title="开始时间：2026/12/01 09:00"', "2026-12-01 09:00"),
            ('title="发布时间：2026-12-01 09:00"', None),
            ('title="开始时间：2026-02-30 09:00"', None),
            ('title="开考时间：2026-12-02 09:00"', None),
        ]:
            html = f'<li {field}><p class="overHidden2">测验</p><p>截止时间：2026-12-01 11:00</p></li>'
            item, = _extract_exams(html, COURSE, datetime(2026, 11, 30))
            self.assertEqual(item["startTime"], expected)
            self.assertEqual(item["status"], "未开始" if expected else "待考")

    def test_parses_go_test_arguments_and_deduplicates(self):
        item = """
        <li><div onclick="goTest('100', 99, 88, '2026-12-01 23:59:00.0', 3600, 0, 'abc', '待做');">
          <p class="overHidden2 fl">期末测试</p><p class="status fl">待做</p>
        </div></li>
        """

        exams = _extract_exams(item + item, COURSE, datetime(2026, 11, 27))

        self.assertEqual(len(exams), 1)
        self.assertEqual(exams[0]["examId"], "99")
        self.assertEqual(exams[0]["endTime"], "2026-12-01 23:59")
        self.assertEqual(exams[0]["status"], "待考")


class PaginationTests(unittest.TestCase):
    def paged_response(self, rows, current):
        html = f"""
        <ul>{rows}</ul>
        <div class="pageDiv" id="page"></div>
        <script>
          $("#page").paging({{
            nowPage: {current}, pageNum: 2, buttonNum: 9,
            callback: function(num) {{ location.href = "...&pageNum=" + num; }}
          }});
        </script>
        """
        return Mock(text=html, url="https://mooc1.chaoxing.com/list", status_code=200)

    @patch("backend.crawler.common.sleep")
    def test_fetches_all_pages_and_deduplicates_rows(self, _sleep):
        for fetch, token, id_field, make_row in (
            (
                fetch_homework, "work_enc", "workId",
                lambda id_: f'<li onclick="goTask(this);" data="/task?workId={id_}">'
                f'<p class="overHidden2">作业 {id_}</p></li>',
            ),
            (
                fetch_exam, "exam_enc", "examId",
                lambda id_: f'<li><p class="overHidden2">考试 {id_}</p>'
                f'<div onclick="viewExamAnswer({id_});"></div></li>',
            ),
        ):
            with self.subTest(fetch=fetch.__name__):
                session = Mock()
                session.get.side_effect = [
                    self.paged_response(make_row(101), 1),
                    self.paged_response(make_row(101) + make_row(102), 2),
                ]
                items = fetch(COURSE, session=session, **{token: "test"})
                self.assertEqual([item[id_field] for item in items], ["101", "102"])
                first, second = [call.kwargs["params"] for call in session.get.call_args_list]
                self.assertEqual(second, {**first, "pageNum": 2})

    @patch("backend.crawler.common.sleep")
    def test_repeated_first_page_does_not_return_partial_results(self, _sleep):
        session = Mock()
        row = '<li onclick="goTask(this);" data="/task?workId=101"><p class="overHidden2">作业</p></li>'
        session.get.return_value = self.paged_response(row, 1)
        with self.assertRaisesRegex(ValueError, "第 2 页"):
            fetch_homework(COURSE, session=session, work_enc="test")


if __name__ == "__main__":
    unittest.main()
