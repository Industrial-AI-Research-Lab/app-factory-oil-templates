
import math
from typing import Any

__all__ = ("require_non_blank", "reject_bool", "require_finite")


def require_non_blank(value: str) -> str:
    """Reject blank strings, preserving original whitespace."""
    if not value.strip():
        raise ValueError("must be non-empty")
    return value


def reject_bool(value: Any) -> Any:
    """Reject bool before Pydantic coercion."""
    if isinstance(value, bool):
        raise ValueError("must not be a boolean")
    return value


def require_finite(value: Any) -> Any:
    """Require finite number, passing other types through for Pydantic."""
    if isinstance(value, bool):
        raise ValueError("must not be a boolean")
    if isinstance(value, (int, float)) and not math.isfinite(value):
        raise ValueError("must be finite")
    return value
