import io
import json
import urllib.error

import pytest

from ci_failure_agent.github import GitHubError, truncate_body, upsert_pr_comment
from ci_failure_agent.report import COMMENT_MARKER


class FakeAPI:
    def __init__(self, pages):
        self.pages = pages
        self.requests = []

    def __call__(self, req):
        self.requests.append(req)
        if req.get_method() == "GET":
            page = int(req.full_url.rsplit("page=", 1)[1])
            data = self.pages[page - 1] if page <= len(self.pages) else []
        else:
            data = {"id": 99, "html_url": "https://github.com/o/r/pull/1#c99"}
        return io.BytesIO(json.dumps(data).encode())


def test_creates_comment_when_none_exists():
    api = FakeAPI([[{"id": 1, "body": "unrelated"}]])
    res = upsert_pr_comment("o/r", 1, "hello", "tok", opener=api)
    assert res == {"action": "created", "id": 99, "url": "https://github.com/o/r/pull/1#c99"}
    post = api.requests[-1]
    assert post.get_method() == "POST" and post.full_url.endswith("/repos/o/r/issues/1/comments")
    assert json.loads(post.data)["body"].startswith(COMMENT_MARKER)
    assert post.get_header("Authorization") == "Bearer tok"


def test_updates_existing_comment_across_pages():
    first = [{"id": i, "body": "x"} for i in range(100)]
    api = FakeAPI([first, [{"id": 555, "body": f"{COMMENT_MARKER}\nold"}]])
    res = upsert_pr_comment("o/r", 7, f"{COMMENT_MARKER}\nnew", "tok", opener=api)
    assert res["action"] == "updated" and res["id"] == 555
    patch = api.requests[-1]
    assert patch.get_method() == "PATCH" and patch.full_url.endswith("/issues/comments/555")


def test_http_errors_raise():
    def opener(req):
        raise urllib.error.HTTPError(req.full_url, 403, "no", {}, io.BytesIO(b"forbidden"))

    with pytest.raises(GitHubError, match="403"):
        upsert_pr_comment("o/r", 1, "x", "t", opener=opener)

    def offline(req):
        raise urllib.error.URLError("dns")

    with pytest.raises(GitHubError, match="dns"):
        upsert_pr_comment("o/r", 1, "x", "t", opener=offline)


def test_truncate_body():
    assert truncate_body("abc", 10) == "abc"
    out = truncate_body("a" * 200, 100)
    assert len(out) == 100 and "truncated" in out
