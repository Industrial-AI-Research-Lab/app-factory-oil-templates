"""A SAMPO failure becomes `E_SCHEDULING_FAILED` for the client; the log keeps the class that failed and the stage.

The exception text must never reach the log; the stage and the class that failed are enough to diagnose.
"""


import logging

import pytest

pytest.importorskip("sampo")

from planning_adapter import scheduler_adapter  # noqa: E402


class SampoInternalError(Exception):
    pass


def test_a_failing_contractor_generation_is_logged_with_stage_and_class_but_not_text(monkeypatch, caplog):
    def broken(**kwargs):
        raise SampoInternalError("secret-host.internal password=private-value")

    monkeypatch.setattr(scheduler_adapter, "get_contractor_by_wg", broken)
    with caplog.at_level("ERROR"):
        with pytest.raises(RuntimeError, match="^E_SCHEDULING_FAILED$") as raised:
            scheduler_adapter.build_contractors(object(), 1)
    assert raised.value.__suppress_context__
    errors = [r for r in caplog.records if r.name == scheduler_adapter.logger.name and r.levelno == logging.ERROR]
    assert [r.args for r in errors] == [("contractors", "SampoInternalError")]
    assert "private-value" not in caplog.text and "secret-host" not in caplog.text


