"""The schedule_project description names every ERROR_CODE; the agent bundle names only real codes.

The description is generated from ERROR_CODES, so a code added to the registry reaches the agent by construction.
"""

import asyncio
import json
import re
from pathlib import Path

import planning_mcp.server as srv
from planning_adapter.config import ERROR_CODES

BUNDLE = Path(__file__).resolve().parents[3] / "examples" / "configurations" / "oil-gas" / "oil-gas-mcp-bundle.json"
CODE = re.compile(r"\bE_[A-Z_]+\b")


def description() -> str:
    tools = {tool.name: tool for tool in asyncio.run(srv.mcp.list_tools())}
    return tools["schedule_project"].description


def test_the_registry_has_no_code_twice():
    assert len(ERROR_CODES) == len(set(ERROR_CODES))


def test_the_tool_description_names_every_code_of_the_registry():
    text = description()
    assert [code for code in ERROR_CODES if code not in text] == []


def test_the_description_says_which_failures_are_retried_once_and_which_never():
    text = description()
    assert "retry once with IDENTICAL arguments" in text
    for code in ("E_RESULT_STORE_UNAVAILABLE", "E_NORM_MISSING", "E_RESULT_TOO_LARGE"):
        assert code in ERROR_CODES


def test_the_bundle_names_only_codes_planning_can_answer_with():
    assert BUNDLE.is_file(), f"agent bundle missing at {BUNDLE}"
    prompt = json.loads(BUNDLE.read_text(encoding="utf-8"))["items"]["agents"][0]["system_prompt"]
    own = {code for code in CODE.findall(prompt) if not code.startswith("E_GRAPH_")}  # E_GRAPH_* are Semantic's
    assert own - set(ERROR_CODES) == set(), "named in the bundle, absent in planning config.ERROR_CODES"


def test_the_bundle_points_the_agent_to_the_tool_descriptions_instead_of_copying_the_registry():
    assert BUNDLE.is_file(), f"agent bundle missing at {BUNDLE}"
    prompt = json.loads(BUNDLE.read_text(encoding="utf-8"))["items"]["agents"][0]["system_prompt"]
    assert "descriptions of map_project_graph and schedule_project" in prompt
    assert len(set(CODE.findall(prompt))) < len(ERROR_CODES) // 2, "the registry lives in the tool description"


def test_the_planning_phase_is_given_the_request_its_options_come_from():
    """A phase sees only the keys it reads; without `user_prompt` a requested algorithm or start date is lost."""
    (workflow,) = json.loads(BUNDLE.read_text(encoding="utf-8"))["items"]["workflows"]
    plan = next(node for node in workflow["nodes"] if node["id"] == "plan")
    assert {"user_prompt", "oil_gas_mapping_artifact"} <= set(plan["reads"])
