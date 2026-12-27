import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from backend import app


def course(number):
    return dict(courseId=str(number), classId="1", name=f"模拟课程 {number}")


def task(item):
    return dict(item, workId="123", title="模拟作业", status="待交")


class CourseSelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old, self.new, self.extra = map(course, (1, 2, 3))
        self.clock = MagicMock(return_value=time.time())
        self.headers = {"Origin": app.LOCAL_URL, "X-Dashboard-Request": "1"}
        settings = [
            patch.dict(app.SETTINGS, mode="standalone"),
            patch.object(app.refresh_guard, "now", self.clock),
            patch("requests.Session.send", side_effect=AssertionError("no live network")),
            patch.multiple(app, DATA_DIR=Path(tmp.name), _COURSE_CHOICE_TIMEOUT=3,
                           _progress={"running": False, "jobId": None}, _course_choice=None,
                           build_session=MagicMock(), verify_login=MagicMock(return_value=True),
                           fetch_courses=MagicMock(return_value=[self.new, self.extra]),
                           fetch_course_encs=MagicMock(return_value={"work": "x", "exam": "y"}),
                           fetch_homework=MagicMock(side_effect=lambda item, **_: [task(item)]),
                           fetch_exam=MagicMock(return_value=[])),
        ]
        for setting in settings:
            setting.start()
            self.addCleanup(setting.stop)
        self.addCleanup(self.finish_running)
        self.client = app.app.test_client()

    def finish_running(self):
        if app._REFRESH_LOCK.locked():
            with app._choice_condition:
                if app._course_choice and app._course_choice["decision"] is None:
                    app._course_choice["decision"] = ("cancel", set())
                    app._choice_condition.notify_all()
            self.wait(lambda data: not data["running"] and not app._REFRESH_LOCK.locked())

    def get(self, path):
        return self.client.get(path, base_url=app.LOCAL_URL).json

    def post(self, path, **body):
        return self.client.post(path, base_url=app.LOCAL_URL, headers=self.headers, json=body)

    def wait(self, ready):
        until = time.monotonic() + 5
        while time.monotonic() < until:
            data = self.get("/api/refresh/status")
            if ready(data):
                return data
            time.sleep(0.01)
        self.fail("Refresh never reached expected state")

    def begin(self):
        queued = self.post("/api/refresh", background=True)
        self.assertEqual(queued.status_code, 202)
        job = self.wait(lambda data: bool(data.get("selection")))
        self.assertEqual(job["jobId"], queued.json["jobId"])
        app.fetch_course_encs.assert_not_called()
        app.fetch_homework.assert_not_called()
        app.fetch_exam.assert_not_called()
        return job

    def confirm(self, job, mode, selected=()):
        return self.post("/api/refresh/selection", jobId=job["jobId"], mode=mode, selected=list(selected))

    def finished(self):
        return self.wait(lambda data: not data["running"] and not app._REFRESH_LOCK.locked())["result"]

    def test_first_confirmation_persists_unchecked_courses_and_allows_restore(self):
        job = self.begin()
        self.assertEqual(job["selection"]["newKeys"], ["2:1", "3:1"])
        self.assertEqual(self.confirm(job, "add", ["99:1"]).status_code, 400)
        self.assertEqual(self.confirm(job, "add", ["2:1"]).status_code, 200)
        self.assertEqual(self.confirm(job, "add", ["3:1"]).status_code, 409)
        self.assertTrue(self.finished()["ok"])
        app.fetch_homework.assert_called_once()
        self.clock.return_value += 61
        self.assertTrue(self.post("/api/refresh").json["ok"])
        self.assertEqual([item["courseId"] for item in self.get("/api/homework")], ["2"])
        info = self.get("/api/courses/manage")
        self.assertEqual([(x["key"], x["included"], x["listed"]) for x in info["courses"]],
                         [("2:1", True, True), ("3:1", False, True)])
        self.assertTrue(self.post("/api/courses/manage", revision=info["revision"], selected=["2:1", "3:1"]).json["ok"])
        self.assertEqual(self.post("/api/courses/manage", revision=info["revision"], selected=[]).status_code, 409)
        self.clock.return_value += 61
        self.assertTrue(self.post("/api/refresh").json["ok"])
        self.assertEqual(sorted(item["courseId"] for item in self.get("/api/homework")), ["2", "3"])

    def test_term_rollover_accepts_totally_different_roster_and_keeps_old_cache(self):
        app._save_cache("courses", {"courses": [self.old]})
        app._save_cache("homework", {"items": [task(self.old)]})
        job = self.begin()
        self.assertTrue(job["selection"]["replaced"])
        self.assertEqual(job["selection"]["previousCount"], 1)
        self.assertFalse(job["selection"]["courses"][0]["listed"])
        self.assertEqual(job["selection"]["courses"][0]["cachedPending"], 1)
        self.assertEqual(self.confirm(job, "replace", ["2:1"]).status_code, 200)
        result = self.finished()
        self.assertTrue(result["ok"])
        self.assertEqual(result["movedOutCount"], 1)
        self.assertEqual(self.get("/api/meta")["removedCourseCount"], 1)
        old, fresh, ignored = self.get("/api/courses/manage")["courses"]
        self.assertEqual((old["included"], old["listed"]), (False, False))
        self.assertEqual((fresh["included"], fresh["listed"]), (True, True))
        self.assertEqual((ignored["included"], ignored["listed"]), (False, True))
        self.assertEqual([item["courseId"] for item in self.get("/api/homework")], ["2"])
        self.assertEqual([item["courseId"] for item in app._load_cache("homework")["items"]], ["1", "2"])
        self.assertFalse(self.get("/api/meta")["partial"])

    def test_cancel_preserves_old_choices_and_skips_task_requests(self):
        app._save_cache("courses", {"courses": [self.old]})
        job = self.begin()
        self.assertEqual(self.confirm(job, "cancel").status_code, 200)
        self.assertEqual(self.finished()["code"], "SELECTION_CANCELLED")
        self.assertFalse(app._cache_path("course_scope").exists())
        self.assertEqual(self.get("/api/courses")[0]["courseId"], "1")
        app.fetch_homework.assert_not_called()

    def test_batch_change_scope_hides_old_rows_until_restored(self):
        app.fetch_courses.return_value = [self.old, self.new]
        app._save_cache("courses", {"courses": [self.old], "changes": [
            {"course": self.old["name"], "title": "旧任务变化"}
        ]})
        app._save_cache("homework", {"items": [task(self.old)]})
        job = self.begin()
        self.assertFalse(job["selection"]["replaced"])
        self.assertEqual(self.confirm(job, "replace", ["2:1"]).status_code, 200)
        self.assertTrue(self.finished()["ok"])
        self.assertEqual(self.get("/api/meta")["changes"], [])
        info = self.get("/api/courses/manage")
        self.assertTrue(self.post("/api/courses/manage", revision=info["revision"], selected=["1:1", "2:1"]).json["ok"])
        self.assertEqual(sorted(item["courseId"] for item in self.get("/api/homework")), ["1", "2"])
        self.assertEqual(self.get("/api/meta")["changes"][0]["title"], "旧任务变化")
