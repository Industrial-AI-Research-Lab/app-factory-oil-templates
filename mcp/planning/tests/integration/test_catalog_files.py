
import json
import logging
import os

import pytest
from planning_adapter import normative_catalog
from planning_adapter.config import E_NORM_CATALOG_INVALID, PLANNING_NORMATIVE_CATALOG
from planning_adapter.errors import PlanningRuntimeError


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return {PLANNING_NORMATIVE_CATALOG: str(path)}


def test_load_catalog_from_environment(tmp_path, catalog_data):
    environment = write(tmp_path / "catalog.json", catalog_data)

    assert (
        normative_catalog.load_catalog(environment).version == catalog_data["version"]
    )


@pytest.mark.parametrize("path", [None, "", "  "])
def test_an_unset_catalog_path_is_a_configuration_failure(path):
    environment = {} if path is None else {PLANNING_NORMATIVE_CATALOG: path}
    with pytest.raises(PlanningRuntimeError, match=f"^{E_NORM_CATALOG_INVALID}$"):
        normative_catalog.load_catalog(environment)


def test_size_limit_accepts_boundary_and_refuses_one_extra_byte(
    tmp_path, catalog_data, monkeypatch
):
    body = json.dumps(catalog_data).encode()
    monkeypatch.setattr(normative_catalog, "PLANNING_MAX_CATALOG_BYTES", len(body))
    path = tmp_path / "catalog.json"
    path.write_bytes(body)
    environment = {PLANNING_NORMATIVE_CATALOG: str(path)}
    assert (
        normative_catalog.load_catalog(environment).version == catalog_data["version"]
    )

    path.write_bytes(body + b" ")

    with pytest.raises(PlanningRuntimeError) as refused:
        normative_catalog.load_catalog(environment)
    assert refused.value.code == E_NORM_CATALOG_INVALID


def test_unchanged_file_keeps_the_same_catalog_contents(tmp_path, catalog_data):
    environment = write(tmp_path / "catalog.json", catalog_data)
    first = normative_catalog.load_catalog(environment)

    assert normative_catalog.load_catalog(environment) == first


@pytest.mark.parametrize(
    "same_size", [False, True], ids=["changed-size", "changed-mtime"]
)
def test_changed_file_replaces_previous_contents(tmp_path, catalog_data, same_size):
    path = tmp_path / "catalog.json"
    environment = write(path, catalog_data)
    normative_catalog.load_catalog(environment)
    previous = path.stat()
    catalog_data["catalog_id"] = (
        catalog_data["catalog_id"][::-1]
        if same_size
        else "another-catalog-with-a-longer-id"
    )
    write(path, catalog_data)
    modified_ns = previous.st_mtime_ns
    if same_size:
        modified_ns += 1_000_000_000  # advance one second; size remains unchanged
    os.utime(path, ns=(previous.st_atime_ns, modified_ns))

    assert (
        normative_catalog.load_catalog(environment).catalog_id
        == catalog_data["catalog_id"]
    )


def test_broken_file_is_refused_repeatedly_and_can_be_corrected(tmp_path, catalog_data):
    path = tmp_path / "catalog.json"
    path.write_text("{not json", encoding="utf-8")
    environment = {PLANNING_NORMATIVE_CATALOG: str(path)}
    for _ in range(2):
        with pytest.raises(PlanningRuntimeError) as refused:
            normative_catalog.load_catalog(environment)
        assert refused.value.code == E_NORM_CATALOG_INVALID

    write(path, catalog_data)

    assert (
        normative_catalog.load_catalog(environment).catalog_id
        == catalog_data["catalog_id"]
    )


def test_removed_file_is_refused_after_a_successful_load(tmp_path, catalog_data):
    path = tmp_path / "catalog.json"
    environment = write(path, catalog_data)
    normative_catalog.load_catalog(environment)
    path.unlink()

    with pytest.raises(PlanningRuntimeError) as refused:
        normative_catalog.load_catalog(environment)

    assert refused.value.code == E_NORM_CATALOG_INVALID


@pytest.mark.parametrize(
    "case,reason",
    [
        ("absent", "not_found"),
        ("too_large", "too_large"),
        ("not_json", "invalid_json"),
        ("wrong_schema", "invalid_schema"),
    ],
)
def test_unusable_catalog_is_refused_with_safe_diagnostics(
    tmp_path, caplog, catalog_data, monkeypatch, case, reason
):
    limit = len(json.dumps(catalog_data).encode())
    monkeypatch.setattr(normative_catalog, "PLANNING_MAX_CATALOG_BYTES", limit)
    path = tmp_path / "private-directory-name.json"
    contents = {
        "too_large": b" " * (limit + 1),
        "not_json": b"{PRIVATE-CONTENT",
        "wrong_schema": b'{"schema":"normative-catalog/v1","PRIVATE-FIELD":1}',
    }
    if case in contents:
        path.write_bytes(contents[case])

    with caplog.at_level("WARNING"), pytest.raises(PlanningRuntimeError) as refused:
        normative_catalog.load_catalog({PLANNING_NORMATIVE_CATALOG: str(path)})

    assert refused.value.code == E_NORM_CATALOG_INVALID
    reasons = [r.args[0] for r in caplog.records if r.name == normative_catalog.logger.name and r.levelno == logging.WARNING]
    assert reasons == [reason]
    assert all(
        private not in caplog.text + str(refused.value)
        for private in (str(tmp_path), "private-directory-name", "PRIVATE")
    )
