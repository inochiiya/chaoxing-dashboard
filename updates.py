"""Manual, anonymous lookup of the latest full release."""
import json
import re
from pathlib import Path

import requests

VERSION = Path(__file__).with_name("VERSION").read_text("ascii").strip()
REPO = "inochiiya/chaoxing-dashboard"
REPO_URL = f"https://github.com/{REPO}"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
LIMIT = 512 * 1024


def version_key(tag):
    if not isinstance(tag, str) or not re.fullmatch(r"v?[0-9]{1,9}(?:\.[0-9]{1,9}){2}", tag):
        raise ValueError("Invalid release version")
    return tuple(map(int, tag.removeprefix("v").split(".")))


def check_release():
    try:
        # Use neither the course session nor implicit .netrc credentials.
        with requests.get(LATEST, headers={"Accept": "application/vnd.github+json"},
                          auth=lambda req: req, timeout=(4, 7), stream=True,
                          allow_redirects=False) as response:
            if response.status_code == 404:
                return {"error": "暂无公开版本，或仓库暂不可访问。"}
            if response.status_code in (403, 429):
                return {"error": "GitHub 限制了请求，请稍后重试。"}
            if response.status_code != 200:
                return {"error": "GitHub 暂时无法提供版本信息。"}
            if response.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ValueError
            raw = bytearray()
            for chunk in response.iter_content(16384):
                raw.extend(chunk)
                if len(raw) > LIMIT:
                    raise ValueError
        release = json.loads(raw)
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            raise ValueError
        tag = release.get("tag_name")
        newer = version_key(tag) > version_key(VERSION)
        notes = release.get("body") or ""
        published = release.get("published_at") or ""
        if not isinstance(notes, str) or not isinstance(published, str):
            raise ValueError
        return dict(newer=newer, version=tag.removeprefix("v"), published=published[:10],
                    notes=notes[:12000], url=f"{REPO_URL}/releases/tag/{tag}")
    except requests.RequestException:
        return {"error": "无法连接 GitHub，请检查网络后重试。"}
    except (ValueError, RecursionError):
        return {"error": "无法识别 GitHub 返回的版本信息。"}
