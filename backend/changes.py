"""Compare two successful snapshots of one course and task type."""
from datetime import datetime

LABELS = {"homework": "作业", "exam": "考试"}


def course_key(item):
    return str(item["courseId"]), str(item["classId"])


def _identity(item, kind):
    value = item.get("workId" if kind == "homework" else "examId")
    # An exam without an ID may be rescheduled. Its deadline is not an identity.
    return ("id", str(value)) if value else ("title", item["title"])


def _precision(task):
    if not task.get("endTimeEstimated"):
        return 0
    text = task.get("rawTime") or ""
    for unit, seconds in (("秒", 60), ("分钟", 60), ("小时", 3600), ("天", 86400)):
        if unit in text:
            return seconds
    return 86400


def _deadline_change(old, new):
    # Submitted/closed tasks frequently lose the countdown on Chaoxing.
    if new["status"] in ("已交", "已过期") or old["status"] in ("已交", "已过期"):
        return None
    before, after = old.get("endTime"), new.get("endTime")
    if before == after:
        return None
    if not before or not after:
        # A time label we cannot parse is not evidence that a deadline was removed.
        missing = new if before else old
        if missing.get("rawTime") and "无截止" not in missing["rawTime"]:
            return None
        return "设置截止时间" if after else "取消截止时间"
    try:
        delta = (datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds()
    except (TypeError, ValueError):
        return None
    if abs(delta) <= max(_precision(old), _precision(new)):
        return None
    return "截止提前" if delta < 0 else "截止延后"


def compare_tasks(kind, old_items, new_items, course, timestamp):
    old = {_identity(item, kind): item for item in old_items}
    seen = set()
    changes = []
    for item in new_items:
        key = _identity(item, kind)
        if key in seen:
            continue
        seen.add(key)
        previous = old.get(key)
        event = dict(kind=kind, title=item["title"], course=course.get("name", ""), at=timestamp,
                     courseId=item["courseId"], classId=item["classId"])
        if previous is None:
            changes.append(dict(event, type="new", label="新增" + LABELS[kind]))
            continue
        before, after = previous["status"], item["status"]
        if kind == "exam" and before == "待考" and previous.get("rawStatus") == "未开始" and "startTime" not in previous:
            before = "未开始"
        if before != after:
            label = "状态变化"
            if after == "已交":
                label = "已完成"
            elif before == "已过期" and after in ("待交", "待考", "未开始"):
                label = "重新开放"
            elif before == "未开始" and after == "待考":
                label = "考试开放"
            changes.append(dict(event, type="status", label=label, before=before, after=after))
        label = _deadline_change(previous, item)
        if label:
            changes.append(dict(event, type="deadline", label=label,
                                before=previous.get("endTime") or "未设置",
                                after=item.get("endTime") or "未设置",
                                estimated=bool(previous.get("endTimeEstimated") or item.get("endTimeEstimated"))))
    return changes
