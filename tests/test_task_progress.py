import unittest
from unittest.mock import Mock, patch

import requests

from backend.app import _add_task_progress
from backend.crawler.auth import AccessBlocked
from backend.crawler.task_progress import fetch_task_progress

COURSE = dict(courseId="1", classId="2", cpi="3")
TOKENS = dict(userId="4", enc2="a" * 32, stuenc="b" * 32)
EXAM = dict(status="待考", examHint="完成60%任务点可参加考试")


def response(text="", status=200):
    value = requests.Response()
    value.url = "https://stat2-ans.chaoxing.com/study-data/index"
    value.status_code = status
    value.encoding = "utf-8"
    value._content = text.encode("utf-8")
    return value


class TaskProgressTests(unittest.TestCase):
    def test_reads_statistic_with_issued_token(self):
        session = Mock()
        session.get.side_effect = [
            response('<input id="pEnc" value="' + "c" * 32 + '">'),
            response('{"status":true,"data":{"job":102,"jobFinishRate":100}}'),
        ]
        self.assertEqual(fetch_task_progress(session, COURSE, TOKENS), 100)
        args, kwargs = session.get.call_args
        self.assertTrue(args[0].endswith("/stat2/study-data/job"))
        self.assertEqual(kwargs["params"]["pEnc"], "c" * 32)
        self.assertNotIn("enc2", kwargs["params"])
        self.assertFalse(kwargs["allow_redirects"])

    def test_rate_limit_propagates_and_missing_access_does_not_request(self):
        session = Mock()
        self.assertIsNone(fetch_task_progress(session, COURSE, {}))
        session.get.assert_not_called()
        session.get.return_value = response(status=429)
        with self.assertRaises(AccessBlocked):
            fetch_task_progress(session, COURSE, TOKENS)
        session.get.assert_called_once()

    @patch("backend.app.fetch_task_progress")
    def test_same_course_is_read_once_with_stale_fallback(self, fetch):
        fetch.return_value = None
        old = dict(EXAM, taskProgress=dict(percent=50, updatedAt="2026-12-01T12:00:00"))
        exams = [EXAM.copy(), EXAM.copy(), dict(EXAM, status="已交"), dict(EXAM, examHint="")]
        _add_task_progress(Mock(), COURSE, TOKENS, exams, [old])
        fetch.assert_called_once()
        for exam in exams[:2]:
            self.assertEqual(exam["taskRequirement"], 60)
            self.assertEqual(exam["taskProgress"]["percent"], 50)
            self.assertTrue(exam["taskProgress"]["stale"])
        for exam in exams[2:]:
            self.assertNotIn("taskProgress", exam)
