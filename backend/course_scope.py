"""Persist the dashboard's decisions separately from the upstream roster."""

from .changes import course_key


def course_id(item):
    return ":".join(course_key(item))


def from_cache(courses):
    missing = {
        course_id(row)
        for row in courses.get("sync", [])
        if any(row.get(kind, {}).get("error") == "未在正在学列表中找到该课"
               for kind in ("homework", "exam"))
    }
    return {
        course_id(item): {**item, "included": True, "listed": course_id(item) not in missing}
        for item in courses.get("courses", [])
    }


def reconcile(previous, incoming):
    """Keep disappeared courses and past choices, refresh names from the current roster."""
    courses = {key: dict(item, listed=False) for key, item in previous.items()}
    for item in incoming:
        key = course_id(item)
        courses[key] = dict(item, listed=True, included=previous.get(key, {}).get("included", False))
    return courses


def selection(previous, courses):
    new_keys = [key for key, item in courses.items() if item["listed"] and key not in previous]
    old_listed = {key for key, item in previous.items() if item["listed"]}
    listed = {key for key, item in courses.items() if item["listed"]}
    replaced = bool(old_listed and listed and not old_listed.intersection(listed))
    if not new_keys and not replaced:
        return None
    return dict(newKeys=new_keys, replaced=replaced, previousCount=len(old_listed),
                courses=public_courses(courses))


def apply_selection(courses, new_keys, selected, replace):
    keys = courses if replace else new_keys
    for key in keys:
        courses[key]["included"] = key in selected


def visible(courses, item):
    course = courses.get(course_id(item))
    return bool(course and course["included"] and course["listed"])


def public_courses(courses):
    return [
        dict(key=key, name=item.get("name", "未命名课程"), included=item["included"],
             listed=item["listed"], ended=item.get("ended", False))
        for key, item in courses.items()
    ]
