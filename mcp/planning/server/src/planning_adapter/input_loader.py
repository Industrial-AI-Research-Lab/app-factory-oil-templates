
import csv
import io
import itertools
import math
import re
from collections.abc import Mapping

from pydantic import ValidationError

from .config import (
    E_CSV_INVALID,
    E_DUPLICATE_ID,
    E_EDGE_INVALID,
    E_EMPTY_ROWS,
    E_ENRICHED_INVALID,
    E_INTERNAL,
    E_LIMIT_ROWS,
    E_MEASUREMENT_MISSING,
    E_VOLUME_INVALID,
    PLANNING_MAX_ROWS,
)
from .input_cells import fail_row, parse_edges_cell, parse_enriched_cell, parse_structure_cell
from .models import PlanningRow
from .errors import PlanningRuntimeError, PlanningValidationError
from .source_loader import download_planning_csv

__all__ = ("load_planning_rows",)
_CANONICAL = ("activity_id", "activity_name", "volume", "measurement", "structure", "edges", "granular_unit")
_REQUIRED = frozenset({"activity_id", "activity_name", "volume", "measurement"})
_NUMERIC_RE = re.compile(r"^[+-]?\d+(\.\d+)?([eE][+-]?\d+)?$")
_MAX_CELL_CHARS = 16000


def _score_candidate(content: str, candidate: str) -> tuple[int, int]:
    """Score a delimiter by required headers hit and stable rows over the first six records; (-1, -1) if it cannot parse."""
    try:
        reader = csv.reader(io.StringIO(content), delimiter=candidate, strict=True)
        sample = list(itertools.islice(reader, 6))
    except csv.Error:
        return (-1, -1)
    if not sample:
        return (-1, -1)
    header = [cell.strip() for cell in sample[0]]
    required = len(_REQUIRED.intersection(header))
    stable = sum(1 for record in sample[1:] if len(record) == len(sample[0]))
    return (required, stable)


def _select_delimiter(content: str) -> str:
    """Detect only ';' or ','; tie/default/headers-only selects ';'."""
    if _score_candidate(content, ",") > _score_candidate(content, ";"):
        return ","
    return ";"


def load_planning_rows(
    csv_url: object,
    *,
    environ: Mapping[str, str] | None = None,
    s3_client: object | None = None,
    max_rows: int = PLANNING_MAX_ROWS,
) -> list[PlanningRow]:
    """URL inputs keep the download limit; the row limit is the inline one unless the file mode raises it."""
    content = download_planning_csv(csv_url, environ=environ, s3_client=s3_client).content
    return parse_planning_csv(content, max_rows=max_rows)


def parse_planning_csv(content: str, *, max_rows: int = PLANNING_MAX_ROWS) -> list[PlanningRow]:
    """Parse registered bytes without URL fabrication or a second downloader."""
    try:
        if type(max_rows) is not int or max_rows < 1:
            raise RuntimeError(E_INTERNAL)
        if not isinstance(content, str):
            raise RuntimeError(E_INTERNAL) from None
        if content.startswith("\ufeff"):
            content = content[1:]
        if content.strip() == "":
            raise fail_row(E_EMPTY_ROWS, "empty rows")
        dialect: str = _select_delimiter(content)
        try:
            records = list(csv.reader(io.StringIO(content), delimiter=dialect, strict=True))
        except csv.Error:
            raise fail_row(E_CSV_INVALID, "malformed csv record") from None
        except Exception:
            raise RuntimeError(E_INTERNAL) from None
        if not records:
            raise fail_row(E_EMPTY_ROWS, "empty rows")
        for raw_cell in records[0]:
            if len(raw_cell) > _MAX_CELL_CHARS:
                raise fail_row(E_CSV_INVALID, "cell too large")
        header = [cell.strip() for cell in records[0]]
        if len(set(header)) != len(header):
            raise fail_row(E_CSV_INVALID, "duplicate header")
        for name in header:
            if name not in _CANONICAL:
                raise fail_row(E_CSV_INVALID, "unknown header")
        if not _REQUIRED.issubset(set(header)):
            raise fail_row(E_CSV_INVALID, "missing required header")
        index = {name: pos for pos, name in enumerate(header)}
        data = records[1:]
        if len(data) > max_rows:
            raise fail_row(E_LIMIT_ROWS, "too many rows")
        if len(data) == 0:
            raise fail_row(E_EMPTY_ROWS, "empty rows")
        rows: list[PlanningRow] = []
        seen: set[str] = set()
        has_structure = "structure" in index
        has_edges = "edges" in index
        has_granular = "granular_unit" in index
        for pos, record in enumerate(data, start=1):
            if len(record) != len(header):
                raise fail_row(E_CSV_INVALID, "row width mismatch", pos)
            for cell in record:
                if len(cell) > _MAX_CELL_CHARS:
                    raise fail_row(E_CSV_INVALID, "cell too large", pos)
            activity_id = record[index["activity_id"]]
            activity_name = record[index["activity_name"]]
            measurement = record[index["measurement"]]
            if not activity_id.strip() or not activity_name.strip():
                raise fail_row(E_CSV_INVALID, "missing required value", pos)
            if not measurement.strip():
                raise fail_row(E_MEASUREMENT_MISSING, "missing measurement", pos)
            key = activity_id.strip()
            if key in seen:
                raise fail_row(E_DUPLICATE_ID, "duplicate activity id", pos)
            seen.add(key)
            volume_text = record[index["volume"]].strip()
            if not volume_text or _NUMERIC_RE.fullmatch(volume_text) is None:
                raise fail_row(E_VOLUME_INVALID, "invalid volume", pos)
            try:
                volume = float(volume_text)
            except Exception:
                raise fail_row(E_VOLUME_INVALID, "invalid volume", pos) from None
            if not math.isfinite(volume) or volume < 0:
                raise fail_row(E_VOLUME_INVALID, "invalid volume", pos)
            structure = parse_structure_cell(record[index["structure"]], pos) if has_structure else []
            edges = parse_edges_cell(record[index["edges"]], pos) if has_edges else []
            enriched = parse_enriched_cell(record[index["granular_unit"]], pos) if has_granular else None
            try:
                rows.append(PlanningRow(activity_id=activity_id, activity_name=activity_name, volume=volume, measurement=measurement, structure=structure, edges=edges, enriched=enriched))  # type: ignore[arg-type]
            except ValidationError as exc:
                try:
                    errs = exc.errors()
                    loc: object = errs[0].get("loc", ()) if errs else ()
                    loc = loc[0] if loc else None
                except Exception:
                    raise RuntimeError(E_INTERNAL) from None
                if loc == "enriched":
                    code = E_ENRICHED_INVALID
                elif loc == "edges":
                    code = E_EDGE_INVALID
                elif loc == "volume":
                    code = E_VOLUME_INVALID
                elif loc == "measurement":
                    code = E_MEASUREMENT_MISSING
                elif loc in ("activity_id", "activity_name", "structure"):
                    code = E_CSV_INVALID
                else:
                    raise RuntimeError(E_INTERNAL) from None
                raise fail_row(code, "invalid row value", pos) from None
            except Exception:
                raise RuntimeError(E_INTERNAL) from None
        return rows
    except PlanningValidationError:
        raise
    except PlanningRuntimeError:
        raise
    except Exception:
        raise PlanningRuntimeError(E_INTERNAL) from None
