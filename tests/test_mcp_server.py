import asyncio
import json
from pathlib import Path

import pytest

from ci_failure_agent import mcp_server as ms
from ci_failure_agent.llm import FakeLLM

FIX = Path(__file__).parent / "fixtures"
XML = str(FIX / "shop_report.xml")


def test_parse_and_cluster_functions():
    out = ms.parse_ci_failures([XML])
    assert out["count"] == 12
    text = (FIX / "annotations_only.log").read_text()
    assert ms.parse_ci_failures(text=text)["count"] == 1
    cl = ms.cluster_ci_failures([XML])
    assert cl["summary"] == "12 failures -> 3 root causes"
    assert cl["clusters"][0]["size"] == 5
    with pytest.raises(ValueError):
        ms.parse_ci_failures()


def test_analyze_function_heuristic_and_markdown(sample_repo):
    out = ms.analyze_ci_failures([XML], repo=str(sample_repo), use_llm=False, max_clusters=2)
    assert out["llm"] is None
    assert [a["category"] for a in out["analyses"]] == ["code_bug", "environment"]
    assert out["unanalyzed_clusters"] == 1
    md = ms.analyze_ci_failures([XML], repo=str(sample_repo), use_llm=False, output="markdown")
    assert md.startswith("<!-- ci-failure-agent -->")


def test_analyze_function_with_fake_llm(sample_repo):
    final = {
        "final": {
            "root_cause": "x",
            "category": "dependency",
            "confidence": 0.7,
            "suggested_fix": "pin it",
        }
    }
    llm = FakeLLM([{"tool": "git_diff", "args": {}}, final] * 3)
    out = ms.analyze_ci_failures([XML], repo=str(sample_repo), _llm=llm, mode="llm")
    assert out["llm"] == "fake"
    assert {a["category_source"] for a in out["analyses"]} == {"llm"}
    assert out["analyses"][0]["tool_calls"] == [{"tool": "git_diff", "args": {}}]
    assert {a["category"] for a in out["analyses"]} == {"dependency"}


def _result_json(result):
    sc = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
    if sc:
        return sc.get("result", sc)
    return json.loads(result.content[0].text)


def test_server_over_mcp_protocol(sample_repo):
    from mcp import Client

    server = ms.build_server()

    async def run():
        async with Client(server) as client:
            tools = await client.list_tools()
            names = {t.name for t in tools.tools}
            assert names == {"parse_ci_failures", "cluster_ci_failures", "analyze_ci_failures"}
            analyze = next(t for t in tools.tools if t.name == "analyze_ci_failures")
            schema = getattr(analyze, "input_schema", None) or analyze.inputSchema
            assert "_llm" not in schema["properties"] and "repo" in schema["properties"]
            r = await client.call_tool("cluster_ci_failures", {"paths": [XML]})
            assert _result_json(r)["summary"] == "12 failures -> 3 root causes"
            r = await client.call_tool(
                "analyze_ci_failures",
                {"paths": [XML], "repo": str(sample_repo), "use_llm": False},
            )
            assert _result_json(r)["analyses"][1]["category"] == "environment"

    asyncio.run(run())
