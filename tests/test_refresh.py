import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from backend import app
from backend.changes import compare_tasks
from backend.crawler.common import InvalidList, validate_list

COURSE = dict(courseId="1", classId="2", name="课程")
TASK = dict(courseId="1", classId="2", workId="3", title="练习", status="待交")


class ChangeTests(unittest.TestCase):
    def compare(self, before, after):
        return compare_tasks("homework", [dict(TASK, **before)], [dict(TASK, **after)], COURSE, "now")

    def test_deadline_precision(self):
        old = dict(endTime="2026-01-01 10:00", rawTime="剩余2天", endTimeEstimated=True)
        self.assertFalse(self.compare(old, dict(old, endTime="2026-01-01 21:59")))
        event, = self.compare(old, dict(old, endTime="2026-01-03 12:00"))
        self.assertEqual(event["label"], "截止延后")
        self.assertTrue(event["estimated"])
        event, = self.compare({"endTime": "2026-01-02 13:00"}, {"endTime": "2026-01-02 12:59"})
        self.assertEqual(event["label"], "截止提前")

    def test_status_and_identity(self):
        event, = self.compare({"status": "已过期"}, {"status": "待交"})
        self.assertEqual(event["label"], "重新开放")
        event, = self.compare({"endTime": "2026-01-02 13:00"}, {"status": "已交"})
        self.assertEqual(event["label"], "已完成")
        self.assertFalse(self.compare({}, {"title": "改名"}))
        self.assertEqual(self.compare({}, {"workId": "4"})[0]["type"], "new")

    def test_empty_page_requires_evidence(self):
        for html in ("", "加载失败，暂无数据", "<html>系统异常</html>", "<li><p class='overHidden2'>暂无作业</p></li>"):
            with self.assertRaises(InvalidList):
                validate_list(html, [], "作业")
        validate_list("<div>暂无作业</div>", [], "作业")
        validate_list("<div>暂无考试</div>", [], "考试")

    def test_exam_empty_state_ignores_unrelated_dialog(self):
        listing = '<div class="main task-list"><div class="has-content"><div class="null-data">暂无考试</div></div></div>'
        validate_list(listing + '<div class="popDiv">请输入验证码</div>', [], "考试")
        for content in ["请输入验证码，暂无考试", "加载失败，暂无考试", "页面不完整"]:
            with self.assertRaises(InvalidList):
                validate_list(listing.replace("暂无考试", content), [], "考试")


class RefreshTests(unittest.TestCase):
    def setUp(self):
        deployment = patch.dict(app.SETTINGS, mode="proxy", proxy_header="X-Chaoxing-Proxy-Token")
        deployment.start()
        self.addCleanup(deployment.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        self.headers = {"X-Chaoxing-Proxy-Token": "0" * 64}
        token = directory / "test-token"
        token.write_text("0" * 64)
        for name, value in dict(DATA_DIR=directory, PROXY_TOKEN_FILE=token,
                                build_session=MagicMock(), verify_login=MagicMock(return_value=True),
                                fetch_courses=MagicMock(return_value=[COURSE]),
                                fetch_course_encs=MagicMock(return_value={"work": "a", "exam": "b"}),
                                fetch_homework=MagicMock(return_value=[TASK]),
                                fetch_exam=MagicMock(return_value=[])).items():
            setting = patch.object(app, name, value)
            setting.start()
            self.addCleanup(setting.stop)
        self.client = app.app.test_client()
        app._save_course_scope({app.course_scope.course_id(COURSE): dict(COURSE, listed=True, included=True)})
        # These history tests represent user actions spaced more than a minute apart.
        clock = patch("backend.refresh_guard.now", return_value=1_800_000_000)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def refresh(self, **body):
        self.clock.return_value += 61
        return self.client.post("/api/refresh", headers=self.headers, json=body)

    def meta(self):
        return self.client.get("/api/meta").get_json()

    def test_baseline_failure_retry_and_history(self):
        self.assertTrue(self.refresh().get_json()["ok"])
        before = self.meta()
        self.assertEqual(before["changes"], [])
        app.fetch_homework.side_effect = InvalidList()
        app.fetch_exam.return_value = [dict(TASK, examId="3", status="未开始", url="private")]
        result = self.refresh().get_json()
        self.assertTrue(result["partial"])
        self.assertEqual(result["summary"]["new"], 1)
        meta = self.meta()
        self.assertNotIn("private", str(meta))
        self.assertFalse(meta["sync"][0]["homework"]["ok"])
        self.assertEqual(before["sync"][0]["homework"]["updatedAt"], meta["sync"][0]["homework"]["updatedAt"])
        self.assertEqual(self.client.get("/api/homework").get_json(), [TASK])
        app.fetch_homework.side_effect = None
        app.fetch_homework.return_value = [dict(TASK, status="已交"), dict(TASK, workId="5")]
        app.fetch_exam.reset_mock()
        result = self.refresh(retry=True).get_json()
        self.assertFalse(result["partial"])
        app.fetch_exam.assert_not_called()
        self.assertEqual(result["summary"], dict(new=1, status=1, deadline=0))
        self.assertEqual(len(self.meta()["changes"]), 3)
        self.assertEqual(self.refresh(retry=True).status_code, 400)
        self.assertEqual(sum(self.refresh().get_json()["summary"].values()), 0)
        self.assertEqual(len(self.meta()["changes"]), 3)
        app.fetch_exam.return_value = [dict(TASK, examId="3", status="待考")]
        self.refresh()
        self.assertEqual(self.meta()["changes"][0]["label"], "考试开放")

    def test_background_progress_lock_and_result(self):
        entered, release = threading.Event(), threading.Event()

        def work(*args, **kwargs):
            entered.set()
            release.wait(4)
            return [TASK]

        app.fetch_homework.side_effect = work
        response = self.refresh(background=True)
        try:
            self.assertEqual(response.status_code, 202)
            self.assertTrue(entered.wait(2))
            status = self.client.get("/api/refresh/status").get_json()
            self.assertTrue(status["running"])
            self.assertEqual(status["jobId"], response.get_json()["jobId"])
            self.assertEqual((status["course"], status["done"], status["total"]), ("课程", 0, 1))
            conflict = self.refresh(background=True)
            self.assertEqual(conflict.status_code, 409)
            self.assertEqual(conflict.get_json()["code"], "REFRESH_RUNNING")
            self.assertEqual(conflict.get_json()["jobId"], status["jobId"])
        finally:
            release.set()
            for _ in range(100):
                if not app._REFRESH_LOCK.locked():
                    break
                time.sleep(0.02)
        status = self.client.get("/api/refresh/status").get_json()
        self.assertFalse(status["running"])
        self.assertEqual(status["done"], 1)
        self.assertTrue(status["result"]["ok"])

    def test_legacy_baseline_and_failed_first_exams(self):
        stamp = "2025-01-01T00:00:00"
        app._save_cache("courses", dict(courses=[COURSE], updatedAt=stamp))
        app._save_cache("homework", dict(items=[TASK], updatedAt=stamp))
        app._save_cache("exam", dict(items=[], updatedAt=stamp))
        app.fetch_homework.side_effect = InvalidList()
        app.fetch_exam.return_value = [dict(TASK, examId="12", status="待考")]
        self.refresh()
        self.assertEqual(self.meta()["sync"][0]["homework"]["updatedAt"], stamp)
        self.assertEqual(self.meta()["changes"][0]["label"], "新增考试")
        self.assertEqual(self.meta()["homeworkUpdatedAt"], stamp)

    def test_dropped_course_retains_data_without_blocking_others(self):
        other = dict(COURSE, courseId="99", name="第二门课")
        app.fetch_courses.return_value = [COURSE, other]
        app._save_course_scope({app.course_scope.course_id(c): dict(c, listed=True, included=True)
                                for c in [COURSE, other]})
        app.fetch_homework.side_effect = lambda c, **kw: [dict(TASK, courseId=c["courseId"])]
        with patch("backend.app.time.sleep"):
            self.refresh()
        app.fetch_courses.return_value = [COURSE]
        app.fetch_homework.side_effect = None
        app.fetch_homework.return_value = [dict(TASK, status="已交")]
        self.assertFalse(self.refresh().get_json()["partial"])
        self.assertEqual(self.meta()["summary"]["status"], 1)
        self.assertEqual(len(self.client.get("/api/homework").get_json()), 1)
        self.assertEqual(len(app._load_cache("homework")["items"]), 2)
        self.assertEqual(len(self.meta()["sync"]), 1)
        self.assertFalse(app._read_course_scope()["courses"]["99:2"]["listed"])

    def test_failed_first_refresh_does_not_announce_existing_tasks(self):
        app.fetch_exam.side_effect = InvalidList()
        self.refresh()
        app.fetch_exam.side_effect = None
        app.fetch_exam.return_value = [dict(TASK, examId="a", status="已交")]
        self.refresh(retry=True)
        self.assertEqual(self.meta()["changes"], [])

    def test_history_is_bounded_and_does_not_contain_task_links(self):
        self.refresh()
        app.fetch_homework.return_value = [dict(TASK, workId=str(i), url="private") for i in range(150)]
        self.assertEqual(self.refresh().get_json()["summary"]["new"], 149)
        self.assertEqual(len(self.meta()["changes"]), 100)
        self.assertNotIn("private", str(self.meta()))
