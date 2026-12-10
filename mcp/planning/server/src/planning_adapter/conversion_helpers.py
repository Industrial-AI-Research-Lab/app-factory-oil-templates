
import ast
import math
from datetime import date, datetime

from .config import E_INTERNAL
from .models import ResourceAssignment


def coerce_datetime(value: object) -> datetime:
    try:
        converter = getattr(value, "to_pydatetime", None)
        if callable(converter):
            value = converter()
        if isinstance(value, datetime):
            return value
        if isinstance(value, date):
            return datetime(value.year, value.month, value.day)
    except Exception:
        raise RuntimeError(E_INTERNAL) from None
    raise RuntimeError(E_INTERNAL) from None


def parse_resources(raw: object) -> list[ResourceAssignment]:
    try:
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return []
        items = ast.literal_eval(raw) if isinstance(raw, str) else raw
        if not isinstance(items, dict):
            raise ValueError("invalid shape")
        result = []
        for name, count in items.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError("invalid name")
            if isinstance(count, bool) or not isinstance(count, (int, float)):
                raise ValueError("invalid count")
            if not math.isfinite(count) or count < 0:
                raise ValueError("invalid count")
            result.append(ResourceAssignment(name=name, count=math.ceil(count)))
        return sorted(result, key=lambda item: item.name)
    except Exception:
        raise RuntimeError(E_INTERNAL) from None
