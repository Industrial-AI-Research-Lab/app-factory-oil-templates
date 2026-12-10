from __future__ import annotations

from typing import Any, Sequence

STATUSES = (
    "ok",
    "empty",
    "incomplete",
    "unsupported_version",
    "corrupt_input",
    "timeout",
    "error",
)


def envelope(
    *,
    status: str,
    reason: str = "",
    data: Any = None,
    missing_fields: Sequence[str] | None = None,
) -> dict[str, Any]:
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}")
    return {
        "status": status,
        "reason": reason,
        "format": "well-pad",
        "format_version": "1",
        "source": "pad-7-prototype",
        "data": data,
        "missing_fields": list(missing_fields or ()),
    }
