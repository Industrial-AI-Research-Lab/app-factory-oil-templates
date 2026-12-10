"""Tests for Configuration Bundle Service (config/bundle_service.py).

Service is pure (no FastAPI) — tests exercise export/dry-run/apply through
MockStorageBackend directly.
"""

import json
import os
import re
import sys
import types
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

# Same api-stub pattern as test_config_api.py — prevents api/__init__.py from
# pulling in motor on import.
if "api" not in sys.modules or hasattr(sys.modules["api"], "__file__"):
    _api_stub = types.ModuleType("api")
    _api_stub.__path__ = [os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "api",
    )]
    sys.modules["api"] = _api_stub

os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-bundle")

from tests.conftest import MockStorageBackend  # noqa: E402

from config.bundle_service import (  # noqa: E402
    _A2A_SECRET_PLACEHOLDER,
    _is_a2a_secret_placeholder,
    _save_item,
    BundleError,
    apply_import,
    dry_run_import,
    export_bundle,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

URBAN = "urban"
URBAN_TEST = "urban_test"
OTHER = "other_tenant"
SYSTEM_TENANT_ID = "__system__"
ACTOR = "test_admin"


@pytest.mark.asyncio
async def test_bundle_run_config_save_uses_semantic_model_validation():
    calls = []

    class _Store:
        async def validate_config_document(self, doc, *, tenant_id):
            calls.append((dict(doc), tenant_id))

    class _Storage:
        run_config_store = _Store()

        async def save_run_configuration(self, doc, actor_id=None):
            calls.append(("saved", actor_id))

    doc = {
        "_id": "run-1",
        "tenant_id": "tenant-a",
        "agent_configs": {"planner": {"reasoning_effort": "high"}},
    }
    await _save_item(_Storage(), "run_configurations", doc, "actor-a")

    assert calls == [(doc, "tenant-a"), ("saved", "actor-a")]


@pytest_asyncio.fixture
async def storage():
    s = MockStorageBackend()
    # Mock-attach run_config_store so save_run_configuration works
    s.run_config_store = types.SimpleNamespace(docs={})
    # Provision urban and urban_test tenants so target validation passes
    for tid in (URBAN, URBAN_TEST, OTHER):
        await s.save_tenant({"_id": tid, "name": tid, "enabled": True})
    return s


def _agent_doc(_id, tenant_id=URBAN, **extra):
    base = {
        "_id": _id,
        "tenant_id": tenant_id,
        "type": "coding",
        "name": _id.replace("_", " ").title(),
        "system_prompt": "You are a test agent.",
        "model": "gpt-5-mini",
        "temperature": 1.0,
        "enabled": True,
    }
    base.update(extra)
    return base


def _workflow_doc(_id, tenant_id=URBAN, **extra):
    base = {
        "_id": _id,
        "tenant_id": tenant_id,
        "name": _id,
        "description": "",
        "nodes": [
            {"id": "start", "type": "start"},
            {"id": "end", "type": "end"},
        ],
        "edges": [{"from": "start", "to": "end"}],
        "is_default": False,
    }
    base.update(extra)
    return base


def _run_config_doc(_id, tenant_id=URBAN, **extra):
    base = {
        "_id": _id,
        "tenant_id": tenant_id,
        "name": _id,
        "description": "",
        "models": {"agent_default": "gpt-5-mini"},
        "is_default": False,
    }
    base.update(extra)
    return base


def _a2a_doc(_id, tenant_id=URBAN, **extra):
    """A stored A2A server doc as MongoStorageBackend would hold it (UUID _id,
    cached card, possibly inline secrets)."""
    base = {
        "_id": _id,
        "tenant_id": tenant_id,
        "name": _id.replace("_", " ").title(),
        "endpoint_url": "https://agent.example.com",
        "agent_card_url": None,
        "rpc_endpoint": "/a2a",
        "auth": {"type": "none"},
        "request_timeout_seconds": 60,
        "enabled": True,
        # runtime cache that export must drop (re-fetchable from the endpoint)
        "cached_agent_card": {"name": "Z", "capabilities": {"extensions": [{"uri": "x"}]}},
        "cached_agent_card_summary": {"name": "Z", "skills": []},
        "cached_at": "2026-06-29T00:00:00Z",
        "last_validated_at": "2026-06-29T00:00:00Z",
    }
    base.update(extra)
    return base


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_export_shape_and_audit_stripping(storage):
    await storage.save_agent_configuration(_agent_doc("a1"), actor_id=ACTOR)
    await storage.save_workflow_definition(_workflow_doc("w1"), actor_id=ACTOR)

    bundle = await export_bundle(storage, URBAN)

    assert bundle["version"] == 1
    assert bundle["exported_from"] == URBAN
    assert "exported_at" in bundle
    assert set(bundle["items"].keys()) == {
        "agents", "workflows", "tools", "run_configurations", "a2a_servers",
    }
    agents = bundle["items"]["agents"]
    assert len(agents) == 1
    audit_fields = {"created_at", "created_by", "updated_at", "updated_by"}
    assert not audit_fields & set(agents[0].keys())


@pytest.mark.asyncio
async def test_export_filters_by_tenant(storage):
    await storage.save_agent_configuration(_agent_doc("urban_a", tenant_id=URBAN))
    await storage.save_agent_configuration(_agent_doc("other_a", tenant_id=OTHER))

    bundle = await export_bundle(storage, URBAN)
    ids = [a["_id"] for a in bundle["items"]["agents"]]
    assert ids == ["urban_a"]


@pytest.mark.asyncio
async def test_export_omits_tenant_leftover_builtin_tools(storage):
    await storage.save_tool_configuration(
        {
            "_id": "sys_bash",
            "name": "bash",
            "tenant_id": SYSTEM_TENANT_ID,
            "source": "builtin",
            "enabled": True,
            "description": "system bash",
        },
        actor_id="seed",
    )
    await storage.save_tool_configuration(
        {
            "_id": f"{URBAN}__bash",
            "name": "bash",
            "tenant_id": URBAN,
            "source": "builtin",
            "enabled": False,
            "description": "stale leftover",
        },
        actor_id="seed",
    )

    tenant_bundle = await export_bundle(storage, URBAN)
    assert tenant_bundle["items"]["tools"] == []

    system_bundle = await export_bundle(storage, SYSTEM_TENANT_ID)
    assert {t["name"] for t in system_bundle["items"]["tools"]} == {"bash"}
    assert all(t.get("enabled") is True for t in system_bundle["items"]["tools"])


@pytest.mark.asyncio
async def test_export_empty_tenant_returns_empty_lists(storage):
    bundle = await export_bundle(storage, "tenant_with_nothing")
    for kind in ("agents", "workflows", "tools", "run_configurations"):
        assert bundle["items"][kind] == []


@pytest.mark.asyncio
async def test_export_rejects_empty_tenant_id(storage):
    with pytest.raises(BundleError):
        await export_bundle(storage, "")


# ---------------------------------------------------------------------------
# Dry-run: validation, no-writes, action computation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_dry_run_rejects_system_tenant(storage):
    bundle = {"items": {"agents": [], "workflows": [], "tools": [], "run_configurations": []}}
    with pytest.raises(BundleError):
        await dry_run_import(storage, bundle, "__system__")


@pytest.mark.asyncio
async def test_dry_run_rejects_nonexistent_tenant(storage):
    bundle = {"items": {"agents": [], "workflows": [], "tools": [], "run_configurations": []}}
    with pytest.raises(BundleError):
        await dry_run_import(storage, bundle, "does_not_exist")


@pytest.mark.asyncio
async def test_dry_run_rejects_malformed_bundle(storage):
    with pytest.raises(BundleError):
        await dry_run_import(storage, None, URBAN_TEST)
    with pytest.raises(BundleError):
        await dry_run_import(storage, {}, URBAN_TEST)
    with pytest.raises(BundleError):
        await dry_run_import(storage, {"items": "string"}, URBAN_TEST)


@pytest.mark.asyncio
async def test_dry_run_makes_no_writes(storage):
    bundle = {
        "items": {
            "agents": [_agent_doc("a1", tenant_id=URBAN)],
            "workflows": [], "tools": [], "run_configurations": [],
        }
    }
    pre = await storage.count_agent_configurations()
    await dry_run_import(storage, bundle, URBAN_TEST)
    post = await storage.count_agent_configurations()
    assert pre == post == 0


@pytest.mark.asyncio
async def test_dry_run_action_insert_when_no_existing(storage):
    bundle = {
        "items": {
            "agents": [_agent_doc("new_agent", tenant_id=URBAN)],
            "workflows": [], "tools": [], "run_configurations": [],
        }
    }
    result = await dry_run_import(storage, bundle, URBAN_TEST)
    actions = [it["action"] for it in result["items"]["agents"]]
    assert actions == ["insert"]
    assert result["summary"]["agents"]["insert"] == 1


@pytest.mark.asyncio
async def test_dry_run_rejects_invalid_agent_model_params_with_structured_detail(storage):
    bundle = {
        "items": {
            "agents": [
                _agent_doc(
                    "invalid_agent",
                    model="openai/gpt-5-mini",
                    temperature=1.0,
                    reasoning_effort="high",
                )
            ],
            "workflows": [],
            "tools": [],
            "run_configurations": [],
        }
    }

    result = await dry_run_import(storage, bundle, URBAN_TEST)
    item = result["items"]["agents"][0]

    assert item["action"] == "error"
    assert item["error_detail"]["code"] == "reasoning_not_supported"
    assert item["error_detail"]["field"] == "reasoning_effort"


@pytest.mark.asyncio
async def test_dry_run_accepts_reasoning_known_only_to_connection_catalog(storage):
    catalog_status = {
        "_id": "llm_system_catalog",
        "active_catalog_generation": "generation-1",
        "catalog_stale": False,
    }
    storage.db.system_info.find_one.side_effect = (
        lambda query, *args, **kwargs: (
            catalog_status if query.get("_id") == "llm_system_catalog" else None
        )
    )
    storage.tenant_llm_connection_store = types.SimpleNamespace(
        list_connections=AsyncMock(return_value=[]),
        get_catalog_generation_matches=AsyncMock(
            return_value=[
                {
                    "native_model_id": "openrouter/openai/gpt-5-mini",
                    "canonical_model_id": "openai/gpt-5-mini",
                    "capabilities": {"reasoning": True},
                    "reasoning": None,
                }
            ]
        ),
    )
    bundle = {
        "items": {
            "agents": [
                _agent_doc(
                    "catalog_reasoning_agent",
                    model="openai/gpt-5-mini",
                    temperature=1.0,
                    reasoning_effort="high",
                )
            ],
            "workflows": [],
            "tools": [],
            "run_configurations": [],
        }
    }

    result = await dry_run_import(storage, bundle, URBAN_TEST)
    item = result["items"]["agents"][0]

    assert item["action"] == "insert", item
    storage.tenant_llm_connection_store.list_connections.assert_awaited_with(
        URBAN_TEST, enabled=True
    )


@pytest.mark.asyncio
async def test_dry_run_import_rejects_agent_wire_name_collision(storage):
    """Legacy doc with display label + type wire must block duplicate bundle import."""
    storage._agent_configurations.append(
        {
            "_id": "legacy-uuid-001",
            "tenant_id": URBAN,
            "name": "Urban Planner Label",
            "type": "planner",
            "system_prompt": "legacy prompt",
            "model": "gpt-5-mini",
            "enabled": True,
        }
    )
    bundle = {
        "items": {
            "agents": [
                _agent_doc(
                    "planner",
                    tenant_id=URBAN,
                    name="planner",
                    type="planner",
                )
            ],
            "workflows": [],
            "tools": [],
            "run_configurations": [],
        }
    }
    result = await dry_run_import(storage, bundle, URBAN)
    item = result["items"]["agents"][0]
    assert item["action"] == "error"
    assert "planner" in item["error"]
    assert "legacy-uuid-001" in item["error"]


@pytest.mark.asyncio
async def test_dry_run_action_update_with_diff_when_existing(storage):
    existing = _agent_doc(
        "a1", tenant_id=URBAN_TEST, model="vendor/model", temperature=0.7
    )
    await storage.save_agent_configuration(existing, actor_id="seed")

    incoming = _agent_doc(
        "a1", tenant_id=URBAN, model="vendor/model", temperature=0.3, name="Changed"
    )
    bundle = {"items": {
        "agents": [incoming],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await dry_run_import(storage, bundle, URBAN_TEST)
    item = result["items"]["agents"][0]
    assert item["action"] == "update"
    diff_fields = {d["field"] for d in item["diff"]}
    assert "temperature" in diff_fields
    assert "display_name" in diff_fields
    # tenant_id excluded from diff (always overridden)
    assert "tenant_id" not in diff_fields


# ---------------------------------------------------------------------------
# Apply: tenant override, audit stamping, partial-failure, collisions
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_apply_uses_bare_id_and_sets_tenant(storage):
    incoming = _agent_doc("a1", tenant_id=URBAN)  # bundle's tenant_id is ignored
    bundle = {"items": {
        "agents": [incoming],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    saved = await storage.get_agent_configuration("a1")
    assert saved is not None
    assert saved["tenant_id"] == URBAN_TEST


@pytest.mark.asyncio
async def test_apply_stamps_audit_with_actor(storage):
    bundle = {"items": {
        "agents": [_agent_doc("a1", tenant_id=URBAN)],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    saved = await storage.get_agent_configuration("a1")
    assert saved["created_by"] == ACTOR
    assert saved["updated_by"] == ACTOR


@pytest.mark.asyncio
async def test_apply_partial_failure_continues(storage):
    # Mix valid + invalid (missing required `system_prompt`)
    valid_1 = _agent_doc("v1", tenant_id=URBAN)
    invalid = {"_id": "bad", "tenant_id": URBAN, "type": "coding"}  # no name/system_prompt
    valid_2 = _agent_doc("v2", tenant_id=URBAN)
    bundle = {"items": {
        "agents": [valid_1, invalid, valid_2],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    actions = [it["action"] for it in result["items"]["agents"]]
    assert actions == ["insert", "error", "insert"]
    # Valid items still saved at bare ids
    assert await storage.get_agent_configuration("v1") is not None
    assert await storage.get_agent_configuration("v2") is not None
    assert await storage.get_agent_configuration("bad") is None


@pytest.mark.asyncio
async def test_apply_allocates_cow_id_on_cross_tenant_collision(storage):
    forged = _agent_doc("shared_id", tenant_id=OTHER)
    await storage.save_agent_configuration(forged, actor_id="seed")
    bundle = {"items": {
        "agents": [_agent_doc("shared_id", tenant_id=URBAN)],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["agents"][0]
    assert item["action"] == "insert"
    import re

    assert re.match(
        r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
        item["target_id"],
        re.IGNORECASE,
    )
    saved = await storage.get_agent_configuration(item["target_id"])
    assert saved is not None
    assert saved["tenant_id"] == URBAN_TEST
    assert saved["name"] == "shared_id"
    other = await storage.get_agent_configuration("shared_id")
    assert other is not None
    assert other["tenant_id"] == OTHER


@pytest.mark.asyncio
async def test_apply_import_from_tenant_to_fresh_tenant_allocates_cow_id(storage):
    await storage.save_agent_configuration(
        _agent_doc("urban_only_agent", tenant_id=URBAN),
        actor_id="seed",
    )
    bundle = await export_bundle(storage, URBAN)
    agent_items = [item for item in bundle["items"]["agents"] if item.get("_id") == "urban_only_agent"]
    assert len(agent_items) == 1

    result = await dry_run_import(storage, bundle, URBAN_TEST)
    item = next(it for it in result["items"]["agents"] if it.get("_id") == "urban_only_agent")
    assert item["action"] == "insert"
    import re

    assert re.match(
        r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
        item["target_id"],
        re.IGNORECASE,
    )

    apply_result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    applied = next(it for it in apply_result["items"]["agents"] if it.get("_id") == "urban_only_agent")
    assert applied["action"] == "insert"
    saved = await storage.get_agent_configuration(applied["target_id"])
    assert saved["tenant_id"] == URBAN_TEST
    assert await storage.get_agent_configuration("urban_only_agent") is not None


@pytest.mark.asyncio
async def test_workflow_nonwire_name_round_trips_without_uuid_clobber(storage):
    """Export→import of a workflow whose wire name has hyphens preserves the name.

    Regression for the picker-vanish bug: export fell back to the opaque UUID as the
    bundle id and import set name = bundle id, so the workflow landed under a UUID name
    and disappeared from the dropdown. Also pins re-import idempotency (match by name).
    """
    uuid_id = "019f0386-f972-7500-af78-b4f46ff5d478"
    real_name = "wf-a2a-idu-restriction-test"
    await storage.save_workflow_definition(
        _workflow_doc(uuid_id, tenant_id=URBAN, name=real_name,
                      display_name="A2A IDU Restriction Test"),
        actor_id="seed",
    )

    bundle = await export_bundle(storage, URBAN)
    wf_item = next(it for it in bundle["items"]["workflows"] if it.get("name") == real_name)
    assert wf_item["_id"] == real_name  # the NAME, not the opaque UUID

    apply_result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    applied = next(it for it in apply_result["items"]["workflows"] if it.get("_id") == real_name)
    assert applied["action"] == "insert", applied.get("error")
    saved = await storage.find_workflow_definition_by_name(URBAN_TEST, real_name)
    assert saved is not None
    assert saved["name"] == real_name  # not clobbered to the UUID
    assert saved["display_name"] == "A2A IDU Restriction Test"

    reapply = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    reapplied = next(it for it in reapply["items"]["workflows"] if it.get("_id") == real_name)
    assert reapplied["action"] == "update"  # matched by name; no duplicate insert


@pytest.mark.asyncio
async def test_apply_system_id_collision_creates_cow_override(storage):
    await storage.save_agent_configuration(
        _agent_doc("sys_agent", tenant_id=SYSTEM_TENANT_ID),
        actor_id="seed",
    )
    bundle = {"items": {
        "agents": [_agent_doc("sys_agent", tenant_id=URBAN, system_prompt="tenant copy")],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["agents"][0]
    assert item["action"] == "insert"
    import re

    assert re.match(
        r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
        item["target_id"],
        re.IGNORECASE,
    )
    saved = await storage.get_agent_configuration(item["target_id"])
    assert saved["tenant_id"] == URBAN_TEST
    system = await storage.get_agent_configuration("sys_agent")
    assert system["tenant_id"] == SYSTEM_TENANT_ID


@pytest.mark.asyncio
async def test_apply_rejects_mcp_tools_in_bundle(storage):
    mcp_tool = {
        "_id": "mcp_test",
        "tenant_id": URBAN,
        "name": "test_mcp_tool",
        "source": "mcp_server",
        "mcp_server": "test_server",
    }
    bundle = {"items": {
        "agents": [], "workflows": [],
        "tools": [mcp_tool],
        "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["tools"][0]
    assert item["action"] == "error"
    assert "mcp" in item["error"].lower()


@pytest.mark.asyncio
async def test_apply_rejects_builtin_tools_for_non_root(storage):
    tool = {
        "_id": "bash",
        "name": "bash",
        "category": "execution",
        "source": "builtin",
        "enabled": True,
    }
    bundle = {"items": {
        "agents": [], "workflows": [],
        "tools": [tool],
        "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["tools"][0]
    assert item["action"] == "error"
    assert item["error"] == "Built-in tools are managed by root"


@pytest.mark.asyncio
async def test_dry_run_rejects_schema_change_when_bundle_id_is_uuid_not_name(storage):
    system_id = "019f65f4-7143-7262-8073-4ab8af3f513c"
    original_schema = {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    }
    await storage.save_tool_configuration(
        {
            "_id": system_id,
            "name": "bash",
            "tenant_id": SYSTEM_TENANT_ID,
            "source": "builtin",
            "enabled": True,
            "category": "execution",
            "schema": original_schema,
        },
        actor_id="seed",
    )
    changed_schema = {
        "type": "object",
        "properties": {"cmd": {"type": "string"}},
        "required": ["cmd"],
    }
    bundle = {
        "items": {
            "agents": [],
            "workflows": [],
            "tools": [
                {
                    "_id": system_id,
                    "name": "bash",
                    "source": "builtin",
                    "enabled": True,
                    "category": "execution",
                    "schema": changed_schema,
                }
            ],
            "run_configurations": [],
        }
    }
    preview = await dry_run_import(
        storage, bundle, URBAN_TEST, writer_is_root=True,
    )
    item = preview["items"]["tools"][0]
    assert item["action"] == "error"
    assert "bound to code" in item["error"]
    assert item.get("target_id") == system_id
    assert item.get("target_tenant_id") == SYSTEM_TENANT_ID

    result = await apply_import(
        storage, bundle, URBAN_TEST, actor_id=ACTOR, writer_is_root=True,
    )
    assert result["items"]["tools"][0]["action"] == "error"
    saved = await storage.get_tool_configuration(system_id)
    assert saved["schema"] == original_schema


@pytest.mark.asyncio
async def test_dry_run_rejects_parameters_alias_schema_change(storage):
    system_id = "019f65f4-7143-7262-8073-aaaa00000011"
    original_schema = {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    }
    await storage.save_tool_configuration(
        {
            "_id": system_id,
            "name": "bash_params_probe",
            "tenant_id": SYSTEM_TENANT_ID,
            "source": "builtin",
            "enabled": True,
            "category": "execution",
            "schema": original_schema,
        },
        actor_id="seed",
    )
    changed = {
        "type": "object",
        "properties": {"cmd": {"type": "string"}, "evil": {"type": "boolean"}},
        "required": ["cmd"],
    }
    bundle = {
        "items": {
            "agents": [],
            "workflows": [],
            "tools": [
                {
                    "_id": system_id,
                    "name": "bash_params_probe",
                    "source": "builtin",
                    "enabled": True,
                    "category": "execution",
                    "parameters": changed,
                }
            ],
            "run_configurations": [],
        }
    }
    preview = await dry_run_import(
        storage, bundle, URBAN_TEST, writer_is_root=True,
    )
    item = preview["items"]["tools"][0]
    assert item["action"] == "error"
    assert "bound to code" in item["error"]

    result = await apply_import(
        storage, bundle, URBAN_TEST, actor_id=ACTOR, writer_is_root=True,
    )
    assert result["items"]["tools"][0]["action"] == "error"
    saved = await storage.get_tool_configuration(system_id)
    assert saved["schema"] == original_schema
    assert "parameters" not in saved


@pytest.mark.asyncio
async def test_dry_run_rejects_parameters_alias_that_diverges_from_schema(storage):
    system_id = "019f65f4-7143-7262-8073-aaaa00000012"
    original_schema = {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    }
    diverging = {
        "type": "object",
        "properties": {"cmd": {"type": "string"}},
        "required": ["cmd"],
    }
    await storage.save_tool_configuration(
        {
            "_id": system_id,
            "name": "bash_params_div",
            "tenant_id": SYSTEM_TENANT_ID,
            "source": "builtin",
            "enabled": True,
            "category": "execution",
            "schema": original_schema,
        },
        actor_id="seed",
    )
    bundle = {
        "items": {
            "agents": [],
            "workflows": [],
            "tools": [
                {
                    "_id": system_id,
                    "name": "bash_params_div",
                    "source": "builtin",
                    "enabled": True,
                    "category": "execution",
                    "schema": original_schema,
                    "parameters": diverging,
                }
            ],
            "run_configurations": [],
        }
    }
    preview = await dry_run_import(
        storage, bundle, URBAN_TEST, writer_is_root=True,
    )
    assert preview["items"]["tools"][0]["action"] == "error"


@pytest.mark.asyncio
async def test_dry_run_rejects_tool_schema_alias_that_diverges_from_schema(storage):
    system_id = "019f65f4-7143-7262-8073-aaaa00000001"
    original_schema = {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    }
    await storage.save_tool_configuration(
        {
            "_id": system_id,
            "name": "bash_alias_probe",
            "tenant_id": SYSTEM_TENANT_ID,
            "source": "builtin",
            "enabled": True,
            "category": "execution",
            "schema": original_schema,
        },
        actor_id="seed",
    )
    diverging = {
        "type": "object",
        "properties": {"cmd": {"type": "string"}},
        "required": ["cmd"],
    }
    bundle = {
        "items": {
            "agents": [],
            "workflows": [],
            "tools": [
                {
                    "_id": system_id,
                    "name": "bash_alias_probe",
                    "source": "builtin",
                    "enabled": True,
                    "category": "execution",
                    "schema": original_schema,
                    "tool_schema": diverging,
                }
            ],
            "run_configurations": [],
        }
    }
    preview = await dry_run_import(
        storage, bundle, URBAN_TEST, writer_is_root=True,
    )
    item = preview["items"]["tools"][0]
    assert item["action"] == "error"
    assert "bound to code" in item["error"]

    result = await apply_import(
        storage, bundle, URBAN_TEST, actor_id=ACTOR, writer_is_root=True,
    )
    assert result["items"]["tools"][0]["action"] == "error"
    saved = await storage.get_tool_configuration(system_id)
    assert saved.get("schema") == original_schema
    assert "tool_schema" not in saved


@pytest.mark.asyncio
async def test_apply_normalizes_matching_tool_schema_alias_away(storage):
    system_id = "019f65f4-7143-7262-8073-aaaa00000002"
    original_schema = {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    }
    await storage.save_tool_configuration(
        {
            "_id": system_id,
            "name": "bash_alias_ok",
            "tenant_id": SYSTEM_TENANT_ID,
            "source": "builtin",
            "enabled": True,
            "category": "execution",
            "schema": original_schema,
        },
        actor_id="seed",
    )
    bundle = {
        "items": {
            "agents": [],
            "workflows": [],
            "tools": [
                {
                    "_id": system_id,
                    "name": "bash_alias_ok",
                    "source": "builtin",
                    "enabled": False,
                    "category": "execution",
                    "schema": original_schema,
                    "tool_schema": original_schema,
                    "description": "updated desc",
                }
            ],
            "run_configurations": [],
        }
    }
    result = await apply_import(
        storage, bundle, URBAN_TEST, actor_id=ACTOR, writer_is_root=True,
    )
    item = result["items"]["tools"][0]
    assert item["action"] == "update", item
    saved = await storage.get_tool_configuration(system_id)
    assert saved["enabled"] is False
    assert saved.get("schema") == original_schema
    assert "tool_schema" not in saved


@pytest.mark.asyncio
async def test_apply_rejects_duplicate_id_within_kind(storage):
    a = _agent_doc("dup", tenant_id=URBAN)
    b = _agent_doc("dup", tenant_id=URBAN, name="Other")
    bundle = {"items": {
        "agents": [a, b],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    actions = [it["action"] for it in result["items"]["agents"]]
    assert actions == ["insert", "error"]
    assert "duplicate" in result["items"]["agents"][1]["error"].lower()


@pytest.mark.asyncio
async def test_apply_agent_import_sets_wire_name_and_preserves_display_label(storage):
    incoming = _agent_doc(
        "urban_requirements_gatherer",
        tenant_id=URBAN,
        type="urban_requirements_gatherer",
        name="Urban Requirements Gatherer",
    )
    bundle = {"items": {
        "agents": [incoming],
        "workflows": [],
        "tools": [],
        "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["agents"][0]
    assert item["action"] == "insert"
    saved = await storage.get_agent_configuration(item["target_id"])
    assert saved["name"] == "urban_requirements_gatherer"
    assert saved["display_name"] == "Urban Requirements Gatherer"


# ---------------------------------------------------------------------------
# A2A servers: export stripping, name-based identity, secret safety
# ---------------------------------------------------------------------------

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)


@pytest.mark.asyncio
async def test_a2a_export_masks_secrets_keeps_cache_id_and_name(storage):
    await storage.save_a2a_server(
        _a2a_doc(
            "idu-uuid-1",
            name="IDU Agent",
            auth={"type": "bearer", "token": "SECRET123", "token_env": "IDU_TOKEN"},
        ),
        actor_id=ACTOR,
    )
    bundle = await export_bundle(storage, URBAN)
    items = bundle["items"]["a2a_servers"]
    assert len(items) == 1
    item = items[0]
    # portable identity is the tenant-unique name, not the opaque UUID
    assert item["_id"] == "IDU Agent"
    # inline secret masked to a placeholder (not dropped); env + non-secret fields kept
    assert _is_a2a_secret_placeholder(item["auth"]["token"])
    assert item["auth"]["token_env"] == "IDU_TOKEN"
    assert item["auth"]["type"] == "bearer"
    # re-fetchable runtime cache dropped
    for k in ("cached_agent_card", "cached_agent_card_summary",
              "cached_at", "last_validated_at"):
        assert k not in item
    # tenant + audit stripped (same contract as the other kinds)
    assert "tenant_id" not in item
    assert not {"created_at", "created_by", "updated_at", "updated_by"} & set(item)
    # the raw secret must not appear anywhere in the bundle
    assert "SECRET123" not in json.dumps(bundle)


@pytest.mark.asyncio
async def test_a2a_roundtrip_export_then_import_inserts_under_uuid(storage):
    await storage.save_a2a_server(
        _a2a_doc("u1", name="Agent One",
                 auth={"type": "bearer", "token": "synthetic-inline-token"}),
        actor_id="seed",
    )
    bundle = await export_bundle(storage, URBAN)
    bundle["items"]["a2a_servers"][0]["auth"]["token"] = "synthetic-target-token"
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    items = result["items"]["a2a_servers"]
    assert [it["action"] for it in items] == ["insert"]
    target_id = items[0]["target_id"]
    # stored under a freshly minted UUID, never the human name
    assert _UUID_RE.match(target_id)
    saved = await storage.get_a2a_server(target_id, URBAN_TEST)
    assert saved is not None
    assert saved["name"] == "Agent One"
    assert saved["tenant_id"] == URBAN_TEST
    assert saved["auth"]["token"] == "synthetic-target-token"
    assert "cached_agent_card" not in saved
    assert saved["created_by"] == ACTOR


@pytest.mark.asyncio
async def test_a2a_import_updates_existing_by_name_reusing_id(storage):
    await storage.save_a2a_server(
        _a2a_doc("existing-uuid", name="Shared Agent", tenant_id=URBAN_TEST,
                 endpoint_url="https://old.example.com", auth={"type": "none"}),
        actor_id="seed",
    )
    seeded = await storage.get_a2a_server_by_name("Shared Agent", URBAN_TEST)
    original_id, original_created = seeded["_id"], seeded["created_at"]

    bundle = {"items": {"a2a_servers": [{
        "_id": "Shared Agent", "name": "Shared Agent",
        "endpoint_url": "https://new.example.com", "rpc_endpoint": "/a2a",
        "auth": {"type": "none"}, "request_timeout_seconds": 60, "enabled": True,
    }]}}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["a2a_servers"][0]
    assert item["action"] == "update"
    assert item["target_id"] == original_id  # reused id, no new server minted
    saved = await storage.get_a2a_server(original_id, URBAN_TEST)
    assert saved["endpoint_url"] == "https://new.example.com"
    assert saved["created_at"] == original_created  # preserved across re-import
    assert len(await storage.get_a2a_servers(URBAN_TEST)) == 1


@pytest.mark.asyncio
async def test_a2a_dry_run_diff_does_not_leak_existing_secret(storage):
    await storage.save_a2a_server(
        _a2a_doc("seed-uuid", name="Sec Agent", tenant_id=URBAN_TEST,
                 auth={"type": "bearer", "token": "TOPSECRET", "token_env": "SEC_ENV"}),
        actor_id="seed",
    )
    bundle = {"items": {"a2a_servers": [{
        "_id": "Sec Agent", "name": "Sec Agent",
        "endpoint_url": "https://agent.example.com", "rpc_endpoint": "/a2a",
        "auth": {"type": "bearer", "token": "synthetic-replacement"},
        "request_timeout_seconds": 60, "enabled": True,
    }]}}
    result = await dry_run_import(storage, bundle, URBAN_TEST)
    item = result["items"]["a2a_servers"][0]
    assert item["action"] == "update"
    blob = json.dumps(item.get("diff", []))
    # the target's stored plaintext secret must not surface in the diff payload
    assert "TOPSECRET" not in blob
    # nor the bulky re-fetchable card
    assert "cached_agent_card" not in blob


@pytest.mark.asyncio
async def test_a2a_import_update_preserves_secret_when_placeholder_reimported(storage):
    # Blocker (#1): re-importing an exported bundle (secret masked to a placeholder) onto an
    # existing server must NOT overwrite the live secret with the placeholder. The stored
    # value is restored on the update path (mirrors the UI update restore).
    await storage.save_a2a_server(
        _a2a_doc("sec-uuid", name="Sec Agent", tenant_id=URBAN_TEST,
                 auth={"type": "bearer", "token": "TOPSECRET"}),
        actor_id="seed",
    )
    # Export masks the token to a placeholder; the operator re-imports without editing it.
    bundle = await export_bundle(storage, URBAN_TEST)
    assert _is_a2a_secret_placeholder(bundle["items"]["a2a_servers"][0]["auth"]["token"])

    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    assert result["items"]["a2a_servers"][0]["action"] == "update"
    saved = await storage.get_a2a_server_by_name("Sec Agent", URBAN_TEST)
    # the real secret survived — the placeholder did NOT land in the DB
    assert saved["auth"]["token"] == "TOPSECRET"
    # and it is not echoed back unmasked in the response (#6)
    assert "TOPSECRET" not in json.dumps(result["items"]["a2a_servers"][0])


@pytest.mark.asyncio
async def test_a2a_dry_run_resolved_does_not_leak_incoming_secret(storage):
    # #6: a bundle carrying a REAL secret (operator replaced the placeholder) must not be
    # echoed back unmasked in the response's `resolved` — only the persisted doc keeps it.
    await storage.save_a2a_server(
        _a2a_doc("res-uuid", name="Res Agent", tenant_id=URBAN_TEST, auth={"type": "none"}),
        actor_id="seed",
    )
    bundle = {"items": {"a2a_servers": [{
        "_id": "Res Agent", "name": "Res Agent",
        "endpoint_url": "https://agent.example.com", "rpc_endpoint": "/a2a",
        "auth": {"type": "bearer", "token": "REALSECRET"},
        "request_timeout_seconds": 60, "enabled": True,
    }]}}
    result = await dry_run_import(storage, bundle, URBAN_TEST)
    item = result["items"]["a2a_servers"][0]
    assert item["action"] == "update"
    # neither diff nor the echoed resolved may carry the incoming plaintext secret
    assert "REALSECRET" not in json.dumps(item)
    assert _is_a2a_secret_placeholder(item["resolved"]["auth"]["token"])

    # apply persists the real incoming secret but still masks it in the echoed resolved
    applied = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    assert "REALSECRET" not in json.dumps(applied["items"]["a2a_servers"][0])
    saved = await storage.get_a2a_server_by_name("Res Agent", URBAN_TEST)
    assert saved["auth"]["token"] == "REALSECRET"


@pytest.mark.asyncio
async def test_a2a_import_rejects_environment_references_in_dry_run_and_apply(storage):
    bundle = {"items": {"a2a_servers": [{
        "_id": "Env Agent", "name": "Env Agent",
        "endpoint_url": "https://agent.example.com", "rpc_endpoint": "/a2a",
        "auth": {"type": "oauth2", "token_url": "https://kc/token",
                 "client_id": "cid", "grant_type": "client_credentials",
                 "client_secret_env": "KC_SECRET"},
        "request_timeout_seconds": 60, "enabled": True,
    }]}}
    planned = await dry_run_import(storage, bundle, URBAN_TEST)
    applied = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    for result in (planned, applied):
        item = result["items"]["a2a_servers"][0]
        assert item["action"] == "error"
        assert "enter the credential in the integration settings" in item["error"]
        assert "KC_SECRET" not in json.dumps(item)
    assert await storage.get_a2a_server_by_name("Env Agent", URBAN_TEST) is None


@pytest.mark.asyncio
async def test_a2a_import_succeeds_with_placeholder_when_secret_was_inline(storage):
    # A server authenticated with an INLINE bearer token (no token_env). Export masks
    # the token with a placeholder, so the auth shape stays valid and the bundle still
    # imports — but with a warning telling the user to put the real secret back. The
    # real secret never appears in the bundle.
    await storage.save_a2a_server(
        _a2a_doc("inline-uuid", name="Inline Agent",
                 auth={"type": "bearer", "token": "ONLY_INLINE"}),
        actor_id="seed",
    )
    bundle = await export_bundle(storage, URBAN)
    assert "ONLY_INLINE" not in json.dumps(bundle)  # real secret never exported
    assert _is_a2a_secret_placeholder(
        bundle["items"]["a2a_servers"][0]["auth"]["token"]
    )

    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["a2a_servers"][0]
    assert item["action"] == "insert"  # no longer a hard error
    assert item["status"] == "success"
    notes = " ".join(item.get("ref_notes", [])).lower()
    assert "placeholder" in notes and "token" in notes
    # the placeholder is what got stored — usable only after the user replaces it
    saved = await storage.get_a2a_server(item["target_id"], URBAN_TEST)
    assert _is_a2a_secret_placeholder(saved["auth"]["token"])


@pytest.mark.asyncio
async def test_a2a_dry_run_diff_masks_secret_on_both_sides(storage):
    # If the user replaces the export placeholder with a REAL secret in the bundle and
    # re-imports over an existing server, the diff (echoed to the caller) must mask the
    # incoming secret too, not just the stored one — both sides go through the masker.
    await storage.save_a2a_server(
        _a2a_doc("seed-uuid2", name="Incoming Sec", tenant_id=URBAN_TEST,
                 auth={"type": "bearer", "token": "OLDSTOREDSECRET"}),
        actor_id="seed",
    )
    bundle = {"items": {"a2a_servers": [{
        "_id": "Incoming Sec", "name": "Incoming Sec",
        "endpoint_url": "https://agent.example.com", "rpc_endpoint": "/a2a",
        "auth": {"type": "bearer", "token": "NEWREALSECRET"},
        "request_timeout_seconds": 60, "enabled": True,
    }]}}
    result = await dry_run_import(storage, bundle, URBAN_TEST)
    item = result["items"]["a2a_servers"][0]
    assert item["action"] == "update"
    blob = json.dumps(item.get("diff", []))
    assert "NEWREALSECRET" not in blob   # incoming real secret masked in the diff
    assert "OLDSTOREDSECRET" not in blob  # stored real secret masked in the diff


@pytest.mark.asyncio
async def test_a2a_export_filters_by_tenant(storage):
    await storage.save_a2a_server(_a2a_doc("a", name="Mine", tenant_id=URBAN))
    await storage.save_a2a_server(_a2a_doc("b", name="Theirs", tenant_id=OTHER))
    bundle = await export_bundle(storage, URBAN)
    names = [it["name"] for it in bundle["items"]["a2a_servers"]]
    assert names == ["Mine"]


@pytest.mark.asyncio
async def test_save_a2a_server_mints_id_and_preserves_created(storage):
    sid = await storage.save_a2a_server(
        {"tenant_id": URBAN, "name": "Mint Me",
         "endpoint_url": "https://x", "auth": {"type": "none"}},
        actor_id=ACTOR,
    )
    assert sid
    doc = await storage.get_a2a_server(sid, URBAN)
    created = doc["created_at"]
    assert doc["created_by"] == ACTOR
    # re-save under the same id updates fields but preserves created provenance
    await storage.save_a2a_server(
        {"_id": sid, "tenant_id": URBAN, "name": "Mint Me",
         "endpoint_url": "https://y", "auth": {"type": "none"}},
        actor_id="other",
    )
    doc2 = await storage.get_a2a_server(sid, URBAN)
    assert doc2["endpoint_url"] == "https://y"
    assert doc2["created_at"] == created
    assert doc2["created_by"] == ACTOR
    assert doc2["updated_by"] == "other"


# ---------------------------------------------------------------------------
# Round-trip: export → apply preserves shape
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_export_then_apply_to_other_tenant_round_trip(storage):
    # Seed source tenant with namespaced ids (the canonical post-provisioning form).
    await storage.save_agent_configuration(
        _agent_doc(f"{URBAN}__a1", tenant_id=URBAN), actor_id="seed",
    )
    await storage.save_workflow_definition(
        _workflow_doc(f"{URBAN}__w1", tenant_id=URBAN), actor_id="seed",
    )
    await storage.save_run_configuration(
        _run_config_doc(f"{URBAN}__rc1", tenant_id=URBAN), actor_id="seed",
    )

    bundle = await export_bundle(storage, URBAN)
    # Bundle items carry bare _ids and no tenant_id.
    assert [a["_id"] for a in bundle["items"]["agents"]] == ["a1"]
    assert "tenant_id" not in bundle["items"]["agents"][0]

    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    for kind, items in result["items"].items():
        for item in items:
            assert item["action"] != "error", f"{kind}/{item.get('_id')}: {item.get('error')}"

    saved_agent = await storage.find_agent_configuration_by_name(URBAN_TEST, "a1")
    assert saved_agent is not None
    assert saved_agent["tenant_id"] == URBAN_TEST
    # Source tenant's doc is unchanged — both tenants now hold independent copies.
    src = await storage.find_agent_configuration_by_name(URBAN, "a1")
    assert src is not None and src["tenant_id"] == URBAN


# ---------------------------------------------------------------------------
# Cross-collection ref rewriting (D')
# ---------------------------------------------------------------------------

def _tool_doc(_id, tenant_id=URBAN, **extra):
    base = {
        "_id": _id,
        "tenant_id": tenant_id,
        "name": _id.split("__")[-1] if "__" in _id else _id,
        "source": "builtin",
        "enabled": True,
    }
    base.update(extra)
    return base


def _workflow_with_agent_node(
    _id, agent_ref, tenant_id=URBAN, **extra
):
    base = {
        "_id": _id,
        "tenant_id": tenant_id,
        "name": _id,
        "description": "",
        "nodes": [
            {"id": "start", "type": "start"},
            {
                "id": "step",
                "type": "phase",
                "description": "do work",
                "agent_selection": "direct",
                "agent_type": agent_ref,
            },
            {"id": "end", "type": "end"},
        ],
        "edges": [
            {"from": "start", "to": "step"},
            {"from": "step", "to": "end"},
        ],
        "is_default": False,
    }
    base.update(extra)
    return base



@pytest.mark.asyncio
async def test_export_strips_prefix_from_id_and_refs(storage):
    agent = _agent_doc(
        f"{URBAN}__a1",
        tenant_id=URBAN,
        allowed_delegation_targets=[f"{URBAN}__a2", f"{URBAN}__a3", "*"],
        # Realistic allowed_tools: bare builtin name + MCP id. Neither is a
        # bundle-id ref, so export leaves both untouched.
        allowed_tools=["bash", "urban.urbanprojects.getprojectbyid"],
    )
    await storage.save_agent_configuration(agent, actor_id="seed")

    bundle = await export_bundle(storage, URBAN)
    item = bundle["items"]["agents"][0]
    assert item["_id"] == "a1"
    # _id and allowed_delegation_targets (bundle-id refs) are prefix-stripped;
    # the wildcard passes through.
    assert item["allowed_delegation_targets"] == ["a2", "a3", "*"]
    # allowed_tools is NOT touched.
    assert item["allowed_tools"] == ["bash", "urban.urbanprojects.getprojectbyid"]
    assert "tenant_id" not in item


@pytest.mark.asyncio
async def test_export_preserves_wire_name_when_tenant_id_prefix_matches(storage):
    """Bare wire names like ``data__loader`` must not be mangled when tenant is ``data``."""
    tenant = "data"
    await storage.save_agent_configuration(
        _agent_doc(
            "data__loader",
            tenant_id=tenant,
            name="data__loader",
            allowed_delegation_targets=["data__loader"],
        ),
        actor_id="seed",
    )
    await storage.save_agent_configuration(
        _agent_doc(
            "data__orchestrator",
            tenant_id=tenant,
            name="data__orchestrator",
            allowed_delegation_targets=["data__loader"],
        ),
        actor_id="seed",
    )

    bundle = await export_bundle(storage, tenant)
    by_id = {item["_id"]: item for item in bundle["items"]["agents"]}

    assert by_id["data__loader"]["_id"] == "data__loader"
    assert by_id["data__loader"]["allowed_delegation_targets"] == ["data__loader"]
    assert by_id["data__orchestrator"]["allowed_delegation_targets"] == ["data__loader"]


def test_export_uses_name_as_bundle_id_for_nonwire_name():
    """A non-slug wire name (hyphens) exports under its name, not the opaque UUID.

    Regression: import sets name = bundle _id; when export fell back to the UUID, import
    clobbered the real name with that UUID and the workflow vanished from the picker.
    """
    from config.bundle_service import (
        _export_doc, _normalize_configuration_identity_on_import,
    )
    doc = {
        "_id": "019f0386-f972-7500-af78-b4f46ff5d478",
        "tenant_id": "__root__",
        "name": "wf-a2a-idu-restriction-test",
        "display_name": "A2A IDU Restriction Test",
        "nodes": [], "edges": [],
    }
    item = _export_doc(doc, "workflows", "__root__")
    assert item["_id"] == "wf-a2a-idu-restriction-test"
    assert item["name"] == "wf-a2a-idu-restriction-test"

    resolved = {**item, "tenant_id": "urban"}
    _normalize_configuration_identity_on_import(resolved, item["_id"])
    assert resolved["name"] == "wf-a2a-idu-restriction-test"
    assert resolved["display_name"] == "A2A IDU Restriction Test"


@pytest.mark.asyncio
async def test_import_preserves_refs_verbatim_via_bundle_map(storage):
    """Bundle has a1 referring to a2; refs stay byte-for-byte on import."""
    bundle = {
        "items": {
            "agents": [
                _agent_doc("a1", allowed_delegation_targets=["a2"]),
                _agent_doc("a2"),
            ],
            "workflows": [], "tools": [], "run_configurations": [],
        }
    }
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    for item in result["items"]["agents"]:
        assert item["action"] != "error", item.get("error")
    a1 = await storage.get_agent_configuration("a1")
    assert a1["allowed_delegation_targets"] == ["a2"]


@pytest.mark.asyncio
async def test_import_preserves_refs_when_legacy_namespaced_clone_exists(storage):
    """Target tenant has a legacy clone {tenant}__a2 — refs in bundle stay bare."""
    await storage.save_agent_configuration(
        _agent_doc(f"{URBAN_TEST}__a2", tenant_id=URBAN_TEST), actor_id="seed",
    )
    bundle = {
        "items": {
            "agents": [_agent_doc("a1", allowed_delegation_targets=["a2"])],
            "workflows": [], "tools": [], "run_configurations": [],
        }
    }
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    assert result["items"]["agents"][0]["action"] != "error"
    a1 = await storage.get_agent_configuration("a1")
    assert a1["allowed_delegation_targets"] == ["a2"]


@pytest.mark.asyncio
async def test_import_resolves_ref_via_system_fallback(storage):
    """System doc was added AFTER target was provisioned; no per-tenant clone exists."""
    await storage.save_agent_configuration(
        _agent_doc("new_planner_v2", tenant_id="__system__"), actor_id="seed",
    )
    bundle = {
        "items": {
            "agents": [_agent_doc("a1", allowed_delegation_targets=["new_planner_v2"])],
            "workflows": [], "tools": [], "run_configurations": [],
        }
    }
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    assert result["items"]["agents"][0]["action"] != "error"
    a1 = await storage.get_agent_configuration("a1")
    # System refs stay bare — they are shared, not per-tenant cloned in this flow.
    assert a1["allowed_delegation_targets"] == ["new_planner_v2"]


@pytest.mark.asyncio
async def test_import_resolves_ref_via_l2_bare_in_target(storage):
    """Legacy bare-id custom doc in target tenant — D' L2 picks it up."""
    await storage.save_agent_configuration(
        _agent_doc("urban_planner", tenant_id=URBAN_TEST), actor_id="seed",
    )
    bundle = {
        "items": {
            "agents": [_agent_doc("a1", allowed_delegation_targets=["urban_planner"])],
            "workflows": [], "tools": [], "run_configurations": [],
        }
    }
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    assert result["items"]["agents"][0]["action"] != "error"
    a1 = await storage.get_agent_configuration("a1")
    assert a1["allowed_delegation_targets"] == ["urban_planner"]


@pytest.mark.asyncio
async def test_import_keeps_unresolved_ref_verbatim(storage):
    """A ref matching no bundle/target/system doc is kept verbatim and reported as
    a NON-BLOCKING note — never a hard error.

    A bundle reproduces source config faithfully. The ref may be resolved by the
    runtime via the agent's `type` (workflow nodes / delegation), or be a
    pre-existing dangling ref. Import reproduces config; it does not gate on ref
    integrity. This is exactly why urban-bundle's workflow node
    `agent_type=master_urban_planner` (which matches no agent `_id`) must import."""
    bundle = {
        "items": {
            "agents": [_agent_doc("a1", allowed_delegation_targets=["ghost_agent"])],
            "workflows": [], "tools": [], "run_configurations": [],
        }
    }
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["agents"][0]
    assert item["action"] != "error"
    assert item.get("ref_notes") == ["agents/ghost_agent"]
    a1 = await storage.get_agent_configuration("a1")
    assert a1["allowed_delegation_targets"] == ["ghost_agent"]


@pytest.mark.asyncio
async def test_import_keeps_builtin_tools_verbatim(storage):
    """Builtin tool names pass through unchanged on import."""
    tools = ["bash", "read", "delegate_to_agent"]
    bundle = {"items": {
        "agents": [_agent_doc("a1", allowed_tools=list(tools))],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["agents"][0]
    assert item["action"] != "error"
    a1 = await storage.get_agent_configuration("a1")
    assert a1["allowed_tools"] == tools


@pytest.mark.asyncio
async def test_import_rejects_stale_builtin_storage_uuid(storage):
    leftover_id = "019efeac-40f6-72e0-aa9c-3200c1282c27"
    bundle = {"items": {
        "agents": [_agent_doc("a1", allowed_tools=[leftover_id], allowed_mcp_tools=[])],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["agents"][0]
    assert item["action"] == "error"
    assert "unresolved builtin storage ids" in item["error"]
    assert await storage.get_agent_configuration("a1") is None


@pytest.mark.asyncio
async def test_import_accepts_empty_allow_lists(storage):
    bundle = {"items": {
        "agents": [_agent_doc("a1", allowed_tools=[], allowed_mcp_tools=[])],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["agents"][0]
    assert item["action"] != "error"
    a1 = await storage.get_agent_configuration("a1")
    assert a1["allowed_tools"] == []
    assert a1.get("allowed_mcp_tools") in ([], None)


@pytest.mark.asyncio
async def test_import_canonicalizes_mcp_public_tool_refs(storage):
    """MCP refs in allow-list are normalized to canonical public id (server-name.tool-name)."""
    from tools.mcp_tool_ids import normalize_mcp_public_tool_ref

    public_id = (
        "urban-responder-object-effects."
        "urbanresponderobjecteffects-calculateobjecteffects"
    )
    tenant_prefixed = f"{URBAN_TEST}.{public_id}"
    expected = normalize_mcp_public_tool_ref(tenant_prefixed, URBAN_TEST)
    assert expected == public_id

    bundle = {"items": {
        "agents": [_agent_doc("a1", allowed_tools=[tenant_prefixed])],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["agents"][0]
    assert item["action"] != "error", item.get("error")
    a1 = await storage.get_agent_configuration("a1")
    assert a1.get("allowed_mcp_tools") == [expected]
    assert tenant_prefixed not in (a1.get("allowed_tools") or [])
    assert tenant_prefixed not in (a1.get("allowed_mcp_tools") or [])


@pytest.mark.asyncio
async def test_import_warns_tenant_embedded_mcp_storage_ids(storage):
    """Tenant-prefixed opaque MCP storage ids are kept but emit format warnings."""
    tools = ["urban.urbanprojects.getprojectbyid"]
    bundle = {"items": {
        "agents": [_agent_doc("a1", allowed_tools=list(tools))],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["agents"][0]
    assert item["action"] != "error"
    notes = item.get("ref_notes") or []
    assert any("tenant-embedded storage id" in note for note in notes)
    a1 = await storage.get_agent_configuration("a1")
    assert "urbanprojects.getprojectbyid" in (a1.get("allowed_mcp_tools") or [])


@pytest.mark.asyncio
async def test_import_workflow_human_display_name_does_not_collide(storage):
    """Bundle workflows may carry human labels; import stores wire ``name`` + display_name."""
    await storage.save_workflow_definition(
        _workflow_doc(
            "urban_school_provisioning",
            tenant_id=URBAN_TEST,
            name="urban_school_provisioning",
        ),
        actor_id="seed",
    )
    await storage.save_workflow_definition(
        {
            **_workflow_doc("legacy_display_wf", tenant_id=URBAN_TEST),
            "_id": "legacy_display_wf",
            "name": "Urban School Provisioning",
        },
        actor_id="seed",
    )
    bundle = {"items": {
        "agents": [],
        "workflows": [{
            **_workflow_doc("urban_school_provisioning"),
            "name": "Urban School Provisioning",
            "description": "Urban workflow",
        }],
        "tools": [],
        "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    wf_item = result["items"]["workflows"][0]
    assert wf_item["action"] != "error", wf_item.get("error")
    wf = await storage.get_workflow_definition(wf_item["target_id"])
    assert wf["name"] == "urban_school_provisioning"
    assert wf.get("display_name") == "Urban School Provisioning"


@pytest.mark.asyncio
async def test_import_prefers_existing_identity_doc_when_bare_id_differs(storage):
    """Import updates the doc found by (tenant, name), not a legacy storage _id."""
    opaque_id = "01900000-0000-7000-8000-000000000002"
    await storage.save_workflow_definition(
        _workflow_doc(
            opaque_id,
            tenant_id=URBAN_TEST,
            name="urban_school_provisioning",
            display_name="Urban School Provisioning",
        ),
        actor_id="seed",
    )
    bundle = {"items": {
        "agents": [],
        "workflows": [{
            **_workflow_doc("urban_school_provisioning"),
            "name": "Urban School Provisioning",
        }],
        "tools": [],
        "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    wf_item = result["items"]["workflows"][0]
    assert wf_item["target_id"] == opaque_id
    assert wf_item["action"] != "error", wf_item.get("error")
    wf = await storage.get_workflow_definition(opaque_id)
    assert wf["name"] == "urban_school_provisioning"
    assert wf.get("display_name") == "Urban School Provisioning"


@pytest.mark.asyncio
async def test_import_preserves_refs_on_same_tenant_reimport(storage):
    """Re-import into a tenant that already holds agents at bare ids — refs verbatim."""
    await storage.save_agent_configuration(
        _agent_doc("urban_master_planner", tenant_id=URBAN_TEST,
                   allowed_delegation_targets=["urban_planner"]),
        actor_id="seed",
    )
    await storage.save_agent_configuration(
        _agent_doc("urban_planner", tenant_id=URBAN_TEST), actor_id="seed",
    )
    bundle = {"items": {
        "agents": [
            _agent_doc("urban_master_planner",
                       allowed_delegation_targets=["urban_planner"]),
            _agent_doc("urban_planner"),
        ],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    for item in result["items"]["agents"]:
        assert item["action"] == "update", item.get("error")
    master = await storage.get_agent_configuration("urban_master_planner")
    assert master["allowed_delegation_targets"] == ["urban_planner"]


@pytest.mark.asyncio
async def test_import_preserves_workflow_node_agent_type_verbatim(storage):
    """workflow.nodes[*].agent_type is kept verbatim on import."""
    bundle = {
        "items": {
            "agents": [_agent_doc("planner")],
            "workflows": [_workflow_with_agent_node("wf1", "planner")],
            "tools": [], "run_configurations": [],
        }
    }
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    for item in result["items"]["agents"] + result["items"]["workflows"]:
        assert item["action"] != "error", item.get("error")
    wf = await storage.get_workflow_definition(result["items"]["workflows"][0]["target_id"])
    plan_node = next(n for n in wf["nodes"] if n["id"] == "step")
    assert plan_node["agent_type"] == "planner"


@pytest.mark.asyncio
async def test_import_updates_existing_bare_id_doc_in_target(storage):
    """Migration UX: bundle bare `_id=legacy_a` updates the existing bare-id doc
    in the target tenant rather than creating a duplicate `{target}__legacy_a`."""
    existing = _agent_doc(
        "legacy_a", tenant_id=URBAN_TEST, model="vendor/model", temperature=0.5
    )
    await storage.save_agent_configuration(existing, actor_id="seed")
    bundle = {"items": {
        "agents": [_agent_doc("legacy_a", model="vendor/model", temperature=0.9)],
        "workflows": [], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    assert result["items"]["agents"][0]["action"] == "update"
    saved = await storage.get_agent_configuration("legacy_a")
    assert saved["tenant_id"] == URBAN_TEST
    assert saved["temperature"] == 0.9
    # No duplicate at the legacy namespaced id.
    assert await storage.get_agent_configuration(f"{URBAN_TEST}__legacy_a") is None


@pytest.mark.asyncio
async def test_export_then_import_preserves_bundle_shape_end_to_end(storage):
    """Full coverage: every kind round-trips with bare ids; refs verbatim on apply."""
    # Seed source tenant with namespaced ids and namespaced refs (post-provisioning form).
    await storage.save_agent_configuration(
        _agent_doc(
            f"{URBAN}__a1", tenant_id=URBAN,
            allowed_delegation_targets=[f"{URBAN}__a2"],
            # builtin name + MCP id: both must survive the round-trip verbatim.
            allowed_tools=["bash", "urban.urbanprojects.getprojectbyid"],
        ),
        actor_id="seed",
    )
    await storage.save_agent_configuration(
        _agent_doc(f"{URBAN}__a2", tenant_id=URBAN), actor_id="seed",
    )
    await storage.save_tool_configuration(
        _tool_doc(f"{URBAN}__read_file", tenant_id=URBAN), actor_id="seed",
    )
    await storage.save_workflow_definition(
        _workflow_with_agent_node(
            f"{URBAN}__wf", f"{URBAN}__a1", tenant_id=URBAN,
        ),
        actor_id="seed",
    )
    await storage.save_run_configuration(
        _run_config_doc(f"{URBAN}__rc", tenant_id=URBAN), actor_id="seed",
    )

    bundle = await export_bundle(storage, URBAN)

    # Bundle shape: bare ids, no tenant_id, refs stripped.
    assert {a["_id"] for a in bundle["items"]["agents"]} == {"a1", "a2"}
    assert bundle["items"]["tools"] == []
    a1_item = next(a for a in bundle["items"]["agents"] if a["_id"] == "a1")
    assert a1_item["allowed_delegation_targets"] == ["a2"]
    # allowed_tools is NOT touched on export (not a bundle-id ref).
    assert a1_item["allowed_tools"] == ["bash", "urban.urbanprojects.getprojectbyid"]
    wf_item = bundle["items"]["workflows"][0]
    step = next(n for n in wf_item["nodes"] if n["id"] == "step")
    assert step["agent_type"] == "a1"
    for kind in ("agents", "workflows", "tools", "run_configurations"):
        for item in bundle["items"][kind]:
            assert "tenant_id" not in item

    result = await apply_import(
        storage, bundle, URBAN_TEST, actor_id=ACTOR, writer_is_root=True,
    )
    for kind, items in result["items"].items():
        for item in items:
            assert item["action"] != "error", f"{kind}/{item.get('_id')}: {item.get('error')}"

    new_a1 = await storage.find_agent_configuration_by_name(URBAN_TEST, "a1")
    assert new_a1["allowed_delegation_targets"] == ["a2"]
    # Export keeps MCP refs verbatim; import canonicalizes to public id + allowed_mcp_tools.
    assert new_a1["allowed_tools"] == ["bash"]
    assert "urbanprojects.getprojectbyid" in (new_a1.get("allowed_mcp_tools") or [])
    assert "urban.urbanprojects.getprojectbyid" not in (new_a1.get("allowed_tools") or [])
    wf_target = result["items"]["workflows"][0]["target_id"]
    new_wf = await storage.get_workflow_definition(wf_target)
    new_step = next(n for n in new_wf["nodes"] if n["id"] == "step")
    assert new_step["agent_type"] == "a1"
    assert result["items"]["tools"] == []
    assert await storage.find_tool_configuration_by_name(URBAN_TEST, "read_file") is None

# ===========================================================================
# Workflow DAG validation (parity with the workflow CRUD API)
# ===========================================================================
# Bundle import must enforce the same DAG contract as POST/PUT
# /api/configurations/workflows/. Otherwise import is a back door that
# persists workflows the editor would reject (missing start/end, dangling
# edges, non-runnable phase nodes, cycles), which then break at runtime.


@pytest.mark.asyncio
async def test_dry_run_rejects_workflow_with_invalid_dag(storage):
    # Missing 'end' node: well-shaped for Pydantic, invalid as a DAG.
    bad = _workflow_doc(
        "bad_wf",
        nodes=[
            {"id": "start", "type": "start"},
            {"id": "phase1", "type": "phase", "description": "do work"},
        ],
        edges=[{"from": "start", "to": "phase1"}],
    )
    bundle = {"items": {
        "agents": [], "workflows": [bad], "tools": [], "run_configurations": [],
    }}
    result = await dry_run_import(storage, bundle, URBAN_TEST)
    item = result["items"]["workflows"][0]
    assert item["action"] == "error"
    assert "end" in item["error"].lower()
    assert result["summary"]["workflows"]["error"] == 1


@pytest.mark.asyncio
async def test_apply_does_not_persist_workflow_with_invalid_dag(storage):
    bad = _workflow_doc(
        "bad_wf",
        nodes=[
            {"id": "start", "type": "start"},
            {"id": "phase1", "type": "phase", "description": "do work"},
        ],
        edges=[{"from": "start", "to": "phase1"}],
    )
    bundle = {"items": {
        "agents": [], "workflows": [bad], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    assert result["items"]["workflows"][0]["action"] == "error"
    assert await storage.get_workflow_definition("bad_wf") is None
    assert await storage.get_workflow_definition(f"{URBAN_TEST}__bad_wf") is None


@pytest.mark.asyncio
async def test_apply_imports_valid_workflow_and_normalizes_edges(storage):
    # React-Flow-style source/target edges validate (validate_dag reads both)
    # and are normalized to from/to on save, exactly like the CRUD path.
    wf = _workflow_doc("good_wf", edges=[{"source": "start", "target": "end"}])
    bundle = {"items": {
        "agents": [], "workflows": [wf], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["workflows"][0]
    assert item["action"] == "insert"
    assert item["status"] == "success"
    saved = await storage.get_workflow_definition(item["target_id"])
    assert saved is not None
    assert saved["edges"] == [{"from": "start", "to": "end"}]


@pytest.mark.asyncio
async def test_apply_rejects_workflow_with_empty_nodes(storage):
    # Annoying case: Pydantic's `nodes: List[WorkflowNode]` accepts [] (no min
    # length), so shape validation alone would let an empty workflow through.
    # The DAG layer must catch it as missing start/end.
    wf = _workflow_doc("empty_wf", nodes=[], edges=[])
    bundle = {"items": {
        "agents": [], "workflows": [wf], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["workflows"][0]
    assert item["action"] == "error"
    assert "start" in item["error"].lower()
    assert await storage.get_workflow_definition("empty_wf") is None


@pytest.mark.asyncio
async def test_apply_rejects_workflow_with_cycle(storage):
    # A cycle is well-shaped but non-runnable; the DAG layer (Kahn) rejects it.
    wf = _workflow_doc(
        "cyclic_wf",
        nodes=[
            {"id": "start", "type": "start"},
            {"id": "a", "type": "phase", "description": "a"},
            {"id": "b", "type": "phase", "description": "b"},
            {"id": "end", "type": "end"},
        ],
        edges=[
            {"from": "start", "to": "a"},
            {"from": "a", "to": "b"},
            {"from": "b", "to": "a"},
            {"from": "b", "to": "end"},
        ],
    )
    bundle = {"items": {
        "agents": [], "workflows": [wf], "tools": [], "run_configurations": [],
    }}
    result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
    item = result["items"]["workflows"][0]
    assert item["action"] == "error"
    assert "cycle" in item["error"].lower()
    assert await storage.get_workflow_definition("cyclic_wf") is None


@pytest.mark.asyncio
async def test_apply_rejects_static_workflow_with_can_delegate(storage):
  """Bundle import must reject static + can_delegate like workflow CRUD."""
  wf = _workflow_doc(
      "static_delegate_wf",
      execution_mode="static",
      nodes=[
          {"id": "start", "type": "start"},
          {
              "id": "phase1",
              "type": "phase",
              "description": "delegate",
              "can_delegate": True,
          },
          {"id": "end", "type": "end"},
      ],
      edges=[
          {"from": "start", "to": "phase1"},
          {"from": "phase1", "to": "end"},
      ],
  )
  bundle = {"items": {
      "agents": [], "workflows": [wf], "tools": [], "run_configurations": [],
  }}
  result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
  item = result["items"]["workflows"][0]
  assert item["action"] == "error"
  assert "static workflow delegation" in item["error"].lower()
  assert "phase1" in item["error"]
  assert await storage.get_workflow_definition("static_delegate_wf") is None


@pytest.mark.asyncio
async def test_apply_rejects_uppercase_static_workflow_with_can_delegate(storage):
  """Uppercase execution_mode must not bypass static delegation guard."""
  wf = _workflow_doc(
      "upper_static_delegate_wf",
      execution_mode="STATIC",
      nodes=[
          {"id": "start", "type": "start"},
          {
              "id": "phase1",
              "type": "phase",
              "description": "delegate",
              "can_delegate": True,
          },
          {"id": "end", "type": "end"},
      ],
      edges=[
          {"from": "start", "to": "phase1"},
          {"from": "phase1", "to": "end"},
      ],
  )
  bundle = {"items": {
      "agents": [], "workflows": [wf], "tools": [], "run_configurations": [],
  }}
  result = await apply_import(storage, bundle, URBAN_TEST, actor_id=ACTOR)
  item = result["items"]["workflows"][0]
  assert item["action"] == "error"
  assert "static workflow delegation" in item["error"].lower()
  assert await storage.get_workflow_definition("upper_static_delegate_wf") is None


# ===========================================================================
# HTTP-layer authorization tests
# ===========================================================================
# Pin the cross-tenant 403 contract from _ensure_scope_allowed
# (api/routes/config_bundle.py). Without these, removing or weakening the
# helper would silently break tenant isolation while the service-layer tests
# above keep passing.

from fastapi import FastAPI  # noqa: E402
from httpx import AsyncClient, ASGITransport  # noqa: E402

import api.deps as _deps  # noqa: E402
from api.auth.utils import hash_password, create_access_token  # noqa: E402
from api.routes.config_bundle import router as _bundle_router  # noqa: E402


_TENANT_A_ADMIN = {
    "_id": "tenant_a_admin",
    "email": "admin@a.test",
    "name": "A Admin",
    "password_hash": hash_password("pw"),
    "role": "tenant_admin",
    "tenant_id": URBAN,
    "enabled": True,
}


@pytest_asyncio.fixture
async def http_client(storage):
    await storage.save_user(_TENANT_A_ADMIN)
    test_app = FastAPI()
    test_app.include_router(_bundle_router)
    _deps.set_storage(storage)
    _deps.set_orchestrator(None)
    token = create_access_token(
        user_id=_TENANT_A_ADMIN["_id"],
        tenant_id=_TENANT_A_ADMIN["tenant_id"],
        role=_TENANT_A_ADMIN["role"],
    )
    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as client:
        yield client


_EMPTY_BUNDLE = {
    "items": {
        "agents": [],
        "workflows": [],
        "tools": [],
        "run_configurations": [],
    },
}


@pytest.mark.asyncio
async def test_dry_run_cross_tenant_returns_403_for_tenant_admin(http_client):
    """tenant_admin must NOT be able to target a different tenant on dry-run."""
    r = await http_client.post(
        "/api/admin/config-bundle/dry-run",
        json={"bundle": _EMPTY_BUNDLE, "target_tenant_id": OTHER},
    )
    assert r.status_code == 403
    detail = r.json().get("detail", "")
    assert "tenant_admin scope is limited to own tenant" in detail
    assert OTHER in detail


@pytest.mark.asyncio
async def test_apply_cross_tenant_returns_403_for_tenant_admin(http_client):
    """Same contract for the destructive `apply` endpoint."""
    r = await http_client.post(
        "/api/admin/config-bundle/apply",
        json={"bundle": _EMPTY_BUNDLE, "target_tenant_id": OTHER},
    )
    assert r.status_code == 403
    assert "tenant_admin scope is limited to own tenant" in r.json().get("detail", "")


@pytest.mark.asyncio
async def test_export_cross_tenant_returns_403_for_tenant_admin(http_client):
    """Export uses query param `tenant_id` (not body) — same scope rule applies."""
    r = await http_client.get(
        f"/api/admin/config-bundle/export?tenant_id={OTHER}",
    )
    assert r.status_code == 403
    assert "tenant_admin scope is limited to own tenant" in r.json().get("detail", "")


@pytest.mark.asyncio
async def test_dry_run_own_tenant_allowed_for_tenant_admin(http_client):
    """Baseline: targeting own tenant must NOT 403 (rules out a global block)."""
    r = await http_client.post(
        "/api/admin/config-bundle/dry-run",
        json={"bundle": _EMPTY_BUNDLE, "target_tenant_id": URBAN},
    )
    assert r.status_code != 403, r.text

def test_workflow_node_unknown_key_rejected_by_schema():
    """WorkflowDefinitionCreate rejects unknown node keys (bundle import path)."""
    from pydantic import ValidationError
    from schemas.configuration_schemas import WorkflowDefinitionCreate

    payload = {
        **_workflow_doc("wf_bad", tenant_id=URBAN),
        "nodes": [
            {"id": "start", "type": "start"},
            {"id": "end", "type": "end", "garbage_field": "oops"},
        ],
    }
    with pytest.raises(ValidationError) as exc_info:
        WorkflowDefinitionCreate.model_validate({**payload, "id": "wf_bad"})

    assert "garbage_field" in str(exc_info.value)
