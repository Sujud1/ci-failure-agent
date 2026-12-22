import pytest

from ci_failure_agent.agent import RepoTools, heuristic_verdict
from ci_failure_agent.models import Category, Cluster, Failure


def _v(failure, tools=None):
    return heuristic_verdict(Cluster(1, "s", [failure]), tools)


@pytest.mark.parametrize(
    "failure,expected",
    [
        (Failure("t", "ModuleNotFoundError", "No module named 'yaml'"), Category.DEPENDENCY),
        (Failure("t", "KeyError", "'API_TOKEN'", 'os.environ["API_TOKEN"]'), Category.ENVIRONMENT),
        (Failure("t", "ConnectionRefusedError", "[Errno 111]"), Category.ENVIRONMENT),
        (
            Failure("t", "AssertionError", "assert 0.31 < 0.2", "elapsed = time.time() - t0"),
            Category.FLAKY,
        ),
        (Failure("t", "TimeoutError", "", ""), Category.FLAKY),
        (
            Failure("t", "TypeError", "f() got an unexpected keyword argument 'x'"),
            Category.DEPENDENCY,
        ),
        (
            Failure(
                "t",
                "AttributeError",
                "x",
                "/venv/lib/python3.12/site-packages/lib/core.py:10: AttributeError",
            ),
            Category.DEPENDENCY,
        ),
        (
            Failure("t", "NameError", "name 'foo' is not defined", file="tests/test_a.py"),
            Category.TEST_BUG,
        ),
        (
            Failure("t", "RuntimeError", "boom", file="tests/conftest.py", kind="error"),
            Category.TEST_BUG,
        ),
        (
            Failure("t", "AssertionError", "assert 3 == 4", file="tests/test_a.py"),
            Category.CODE_BUG,
        ),
        (Failure("t", "ValueError", "bad", file="src/a.py", line=3), Category.CODE_BUG),
        (Failure("t", "ImportError", "something odd"), Category.CODE_BUG),
    ],
)
def test_rules(failure, expected):
    v = _v(failure)
    assert v.category is expected
    assert 0 < v.confidence <= 1 and v.suggested_fix


def test_import_rules_use_repo(sample_repo):
    t = RepoTools(sample_repo)
    v = _v(Failure("t", "ModuleNotFoundError", "No module named 'shop.missing'"), t)
    assert v.category is Category.CODE_BUG
    v = _v(Failure("t", "ImportError", "cannot import name 'parse_sku' from 'shop.catalog'"), t)
    assert v.category is Category.CODE_BUG and "parse_sku" in v.root_cause
    v = _v(Failure("t", "ImportError", "cannot import name 'soft_unicode' from 'markupsafe'"), t)
    assert v.category is Category.DEPENDENCY
    # without repo access, assume project code
    v = _v(Failure("t", "ImportError", "cannot import name 'x' from 'lib'"))
    assert v.category is Category.CODE_BUG
