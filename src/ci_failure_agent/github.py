"""Minimal GitHub REST client for posting/updating the analysis PR comment."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from .report import COMMENT_MARKER

API = "https://api.github.com"
MAX_BODY = 65000  # GitHub limit is 65536 characters


class GitHubError(RuntimeError):
    pass


Opener = Callable[[urllib.request.Request], Any]


def _request(
    method: str, url: str, token: str, payload: dict | None = None, opener: Opener | None = None
) -> Any:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", "ci-failure-agent")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with (opener or urllib.request.urlopen)(req) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        raise GitHubError(f"{method} {url} -> HTTP {e.code}: {e.read()[:300]!r}") from e
    except urllib.error.URLError as e:
        raise GitHubError(f"{method} {url} failed: {e.reason}") from e
    return json.loads(body) if body else None


def truncate_body(body: str, limit: int = MAX_BODY) -> str:
    if len(body) <= limit:
        return body
    note = "\n\n_…report truncated; see the job summary for the full analysis._\n"
    return body[: limit - len(note)] + note


def upsert_pr_comment(
    repo: str,
    pr: int,
    body: str,
    token: str,
    *,
    api: str = API,
    opener: Opener | None = None,
    max_pages: int = 10,
) -> dict[str, Any]:
    """Create the analysis comment, or update the existing one (found by its marker)."""
    if COMMENT_MARKER not in body:
        body = f"{COMMENT_MARKER}\n{body}"
    body = truncate_body(body)
    existing = None
    for page in range(1, max_pages + 1):
        url = f"{api}/repos/{repo}/issues/{pr}/comments?per_page=100&page={page}"
        comments = _request("GET", url, token, opener=opener) or []
        existing = next((c for c in comments if COMMENT_MARKER in (c.get("body") or "")), None)
        if existing or len(comments) < 100:
            break
    if existing:
        url = f"{api}/repos/{repo}/issues/comments/{existing['id']}"
        result = _request("PATCH", url, token, {"body": body}, opener=opener)
        return {"action": "updated", "id": existing["id"], "url": (result or {}).get("html_url")}
    url = f"{api}/repos/{repo}/issues/{pr}/comments"
    result = _request("POST", url, token, {"body": body}, opener=opener) or {}
    return {"action": "created", "id": result.get("id"), "url": result.get("html_url")}
