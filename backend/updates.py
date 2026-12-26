"""Manually check public GitHub releases without using the course session."""
import json
import re
import time

import requests

from .settings import ROOT

VERSION = (ROOT / "VERSION").read_text("ascii").strip()
REPO = "inochiiya/chaoxing-dashboard"
REPO_URL = f"https://github.com/{REPO}"
RELEASES_URL = f"https://api.github.com/repos/{REPO}/releases"
PAGE_SIZE = 100
MAX_PAGES = 10
LIMIT = 4 * 1024 * 1024
TIME_BUDGET = 20


class ReleaseError(Exception):
    """A user-facing error with no remote response content."""


def version_key(tag):
    if not isinstance(tag, str) or not re.fullmatch(r"v?[0-9]{1,9}(?:\.[0-9]{1,9}){2}", tag):
        raise ValueError("Invalid release version")
    return tuple(map(int, tag.removeprefix("v").split(".")))


def _releases():
    deadline = time.monotonic() + TIME_BUDGET
    size = 0
    for page in range(1, MAX_PAGES + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise requests.Timeout
        # Never send implicit .netrc credentials or follow a URL from the Link header.
        with requests.get(RELEASES_URL, params={"per_page": PAGE_SIZE, "page": page},
                          headers={"Accept": "application/vnd.github+json"},
                          auth=lambda req: req, stream=True, allow_redirects=False,
                          timeout=(min(4, remaining), min(7, remaining))) as response:
            if response.status_code == 404:
                raise ReleaseError("暂无公开版本，或仓库暂不可访问。")
            if response.status_code in (403, 429):
                raise ReleaseError("GitHub 限制了请求，请稍后重试。")
            if response.status_code != 200:
                raise ReleaseError("GitHub 暂时无法提供版本信息。")
            if response.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ValueError
            raw = bytearray()
            for chunk in response.iter_content(16384):
                if time.monotonic() >= deadline:
                    raise requests.Timeout
                size += len(chunk)
                if size > LIMIT:
                    raise ReleaseError("版本记录过大，无法完整读取，请前往 GitHub 查看。")
                raw.extend(chunk)
            has_next = "next" in response.links
        releases = json.loads(raw)
        if not isinstance(releases, list) or len(releases) > PAGE_SIZE:
            raise ValueError
        yield from releases
        if not has_next:
            return
    raise ReleaseError("版本记录页数过多，无法完整读取，请前往 GitHub 查看。")


def check_release():
    try:
        current = version_key(VERSION)
        versions = {}
        # Releases can be backported or republished out of version order.
        for release in _releases():
            if not isinstance(release, dict):
                raise ValueError
            if release.get("draft") or release.get("prerelease"):
                continue
            tag = release.get("tag_name")
            try:
                key = version_key(tag)
            except ValueError:
                continue
            if key in versions:
                continue
            notes = release.get("body")
            published = release.get("published_at")
            if not isinstance(notes, str | None) or not isinstance(published, str | None):
                raise ValueError
            versions[key] = tag, {
                "version": tag.removeprefix("v"),
                "published": (published or "")[:10],
                "notes": notes or "",
            }
        if not versions:
            raise ReleaseError("暂无可用的正式版本。")
        tag, latest = versions[max(versions)]
        newer = [versions[key][1] for key in sorted(versions, reverse=True) if key > current]
        return dict(**latest, newer=bool(newer), releases=newer, url=f"{REPO_URL}/releases/tag/{tag}")
    except ReleaseError as error:
        return {"error": str(error)}
    except requests.Timeout:
        return {"error": "检查更新超时，请稍后重试。"}
    except requests.RequestException:
        return {"error": "无法连接 GitHub，请检查网络后重试。"}
    except (ValueError, RecursionError):
        return {"error": "无法识别 GitHub 返回的版本信息。"}
