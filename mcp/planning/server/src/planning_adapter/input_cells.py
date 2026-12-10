"""Cell parsers for the Planning CSV: nested JSON/literal values for structure, edges and granular_unit.

Every failure raises a `PlanningValidationError` that names the row and the code, never the raw cell.
"""

import ast
import json

from .config import (
    E_CSV_INVALID,
    E_EDGE_INVALID,
    E_ENRICHED_INVALID,
    E_LIMIT_EDGES,
    E_LIMIT_STRUCTURE,
    PLANNING_MAX_EDGES_PER_ROW,
    PLANNING_MAX_STRUCTURE_ITEMS,
)
from .errors import PlanningValidationError
from .models import EnrichedUnit

__all__ = ("parse_structure_cell", "parse_edges_cell", "parse_enriched_cell")

_EDGE_TYPES = frozenset({"FS", "SS", "FF", "SF"})
_MAX_NESTED_DEPTH = 3


def fail_row(code: str, hint: str, row: int | None = None) -> PlanningValidationError:
    """Build safe error without raw cells or URL."""
    if row is None:
        return PlanningValidationError(code, hint)
    return PlanningValidationError(code, f"row {row}: {hint}")


def check_depth(value: object, depth: int, row: int) -> None:
    """Bound nested depth to lists/tuples/dicts."""
    if isinstance(value, (dict, list, tuple)):
        if depth > _MAX_NESTED_DEPTH:
            raise fail_row(E_CSV_INVALID, "nested value too deep", row)
        for item in value.values() if isinstance(value, dict) else value:
            check_depth(item, depth + 1, row)
    elif isinstance(value, (str, int, float, bool)) or value is None:
        return
    else:
        raise fail_row(E_CSV_INVALID, "unsupported nested value", row)


def load_nested(text: str, row: int) -> object:
    """Load nested value via JSON first, literal_eval fallback."""
    try:
        value = json.loads(text)
    except Exception:
        try:
            value = ast.literal_eval(text)
        except Exception:
            raise fail_row(E_CSV_INVALID, "invalid nested value", row) from None
    if not isinstance(value, (list, tuple, dict)):
        raise fail_row(E_CSV_INVALID, "invalid nested value", row)
    check_depth(value, 1, row)
    return value


def parse_structure_cell(text: str, row: int) -> list:
    """Parse structure cell preserving order."""
    if text.strip() == "":
        return []
    value = load_nested(text, row)
    if not isinstance(value, (list, tuple)):
        raise fail_row(E_CSV_INVALID, "invalid structure value", row)
    if len(value) > PLANNING_MAX_STRUCTURE_ITEMS:
        raise fail_row(E_LIMIT_STRUCTURE, "too many structure items", row)
    items = []
    for entry in value:
        if not isinstance(entry, (list, tuple)) or len(entry) != 4:
            raise fail_row(E_CSV_INVALID, "invalid structure value", row)
        code, name, level, priority = entry
        if not isinstance(code, str) or not code.strip():
            raise fail_row(E_CSV_INVALID, "invalid structure value", row)
        if not isinstance(name, str) or not name.strip():
            raise fail_row(E_CSV_INVALID, "invalid structure value", row)
        if type(level) is not int or type(priority) is not int:
            raise fail_row(E_CSV_INVALID, "invalid structure value", row)
        items.append((code, name, level, priority))
    return items


def parse_edges_cell(text: str, row: int) -> list:
    """Parse edges cell preserving order."""
    if text.strip() == "":
        return []
    value = load_nested(text, row)
    if not isinstance(value, (list, tuple)):
        raise fail_row(E_EDGE_INVALID, "invalid edge value", row)
    if len(value) > PLANNING_MAX_EDGES_PER_ROW:
        raise fail_row(E_LIMIT_EDGES, "too many edges", row)
    edges = []
    for entry in value:
        if not isinstance(entry, (list, tuple)) or len(entry) != 3:
            raise fail_row(E_EDGE_INVALID, "invalid edge value", row)
        predecessor, conn_type, lag = entry
        if not isinstance(predecessor, str) or not predecessor.strip():
            raise fail_row(E_EDGE_INVALID, "invalid edge value", row)
        if conn_type not in _EDGE_TYPES:
            raise fail_row(E_EDGE_INVALID, "invalid edge value", row)
        if type(lag) is not int:
            raise fail_row(E_EDGE_INVALID, "invalid edge value", row)
        edges.append((predecessor, conn_type, lag))
    return edges


def parse_enriched_cell(text: str, row: int) -> EnrichedUnit | None:
    """Map granular_unit dict/list to EnrichedUnit."""
    if text.strip() == "":
        return None
    value = load_nested(text, row)
    try:
        if isinstance(value, dict):
            if set(value) - {"code", "name", "measurement", "category"}:
                raise fail_row(E_ENRICHED_INVALID, "invalid enriched value", row)
            code, name = value.get("code"), value.get("name")
            measurement, category = value.get("measurement"), value.get("category", "")
            if category is None:
                category = ""
        elif isinstance(value, (list, tuple)) and len(value) == 4:
            code, name, measurement, category = value
            if category is None:
                category = ""
        else:
            raise fail_row(E_ENRICHED_INVALID, "invalid enriched value", row)
        if not isinstance(code, str) or not code.strip():
            raise fail_row(E_ENRICHED_INVALID, "invalid enriched value", row)
        if not isinstance(name, str) or not name.strip():
            raise fail_row(E_ENRICHED_INVALID, "invalid enriched value", row)
        if not isinstance(measurement, str) or not measurement.strip():
            raise fail_row(E_ENRICHED_INVALID, "invalid enriched value", row)
        if not isinstance(category, str):
            raise fail_row(E_ENRICHED_INVALID, "invalid enriched value", row)
        return EnrichedUnit(code=code, name=name, measurement=measurement, category=category)
    except ValueError:
        raise
    except Exception:
        raise fail_row(E_ENRICHED_INVALID, "invalid enriched value", row) from None
