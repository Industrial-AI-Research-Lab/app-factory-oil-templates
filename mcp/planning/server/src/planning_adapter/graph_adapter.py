
import math
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, Sequence, runtime_checkable

if TYPE_CHECKING:
    from sampo.schemas import Worker, WorkUnit
    from sampo.schemas.graph import WorkGraph
    from sampo.schemas.time import Time

from .config import (
    E_CYCLE_DETECTED,
    E_DUPLICATE_ID,
    E_EDGE_INVALID,
    E_EMPTY_ROWS,
    E_ENRICHED_INVALID,
    E_INTERNAL,
    E_LIMIT_EDGES,
    E_LIMIT_ROWS,
    E_LIMIT_STRUCTURE,
    E_MEASUREMENT_MISSING,
    E_MEASUREMENT_MISMATCH,
    E_UNKNOWN_PREDECESSOR,
    E_VOLUME_INVALID,
    PLANNING_MAX_EDGES_PER_ROW,
    PLANNING_MAX_ROWS,
    PLANNING_MAX_STRUCTURE_ITEMS,
)
from .models import EnrichedUnit, PlanningEdge, PlanningRow
from .errors import PlanningValidationError

__all__ = (
    "WorkEstimatorProtocol",
    "GraphBuildResult",
    "validate_planning_rows",
    "work_context",
    "build_work_graph",
)


# No SF: SAMPO's EdgeType has no start-finish link; SF is input-compatible
# but rejected here with E_EDGE_INVALID instead of SAMPO's raw ValueError.
_NORMALIZED_TYPES = frozenset({"FS", "SS", "FF"})

_HISTORY_COLUMNS = (
    "work_id",
    "work_name",
    "granular_name",
    "first_day",
    "last_day",
    "upper_works",
)


@runtime_checkable
class WorkEstimatorProtocol(Protocol):
    """Source-compatible estimator boundary without SAMPO runtime imports."""

    def find_work_resources(
        self,
        model_name: dict[str, str],
        work_volume: float,
        resource_name: list[str] | None = None,
    ) -> list[Any]:
        ...

    def estimate_time(self, work_unit: "WorkUnit", worker_list: list["Worker"]) -> "Time":
        ...


@dataclass(frozen=True)
class GraphBuildResult:
    """Frozen WorkGraph build output preserving deterministic edge order.

    The graph and every SAMPO result use the keys of `activity_ids`; the values are the caller's ids.
    """

    work_graph: "WorkGraph"
    edges: tuple[PlanningEdge, ...]
    activity_ids: dict[str, str]


def _is_present_name(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


def validate_planning_rows(
    rows: Sequence[PlanningRow], *, max_rows: int = PLANNING_MAX_ROWS
) -> tuple[PlanningEdge, ...]:
    """Validate rows and return normalized edges in input order.

    Checks run in fixed order: limits, duplicate ids, edge shapes and edge
    types (FS/SS/FF with integer day lags), known predecessors,
    cycles (Kahn), values. The first violation raises a safe `E_*` error.
    """
    try:
        try:
            count = len(rows)
        except Exception:
            raise RuntimeError(E_INTERNAL) from None
        if count == 0:
            raise ValueError(E_EMPTY_ROWS)
        for row in rows:
            try:
                edge_count = len(row.edges)
                struct_count = len(row.structure)
            except Exception:
                raise RuntimeError(E_INTERNAL) from None
            if count > max_rows:
                raise ValueError(E_LIMIT_ROWS)
            if edge_count > PLANNING_MAX_EDGES_PER_ROW:
                raise ValueError(E_LIMIT_EDGES)
            if struct_count > PLANNING_MAX_STRUCTURE_ITEMS:
                raise ValueError(E_LIMIT_STRUCTURE)
        seen: set[object] = set()
        for row in rows:
            try:
                raw_id = row.activity_id
                key = raw_id.strip() if isinstance(raw_id, str) else raw_id
            except Exception:
                raise RuntimeError(E_INTERNAL) from None
            try:
                if key in seen:
                    raise ValueError(E_DUPLICATE_ID)
                seen.add(key)
            except ValueError:
                raise
            except Exception:
                raise RuntimeError(E_INTERNAL) from None
        for row in rows:
            links = set()
            for edge in row.edges:
                if not isinstance(edge, (list, tuple)) or len(edge) != 3:
                    raise ValueError(E_EDGE_INVALID)
                predecessor, conn_type, lag = edge[0], edge[1], edge[2]
                if not isinstance(predecessor, str) or not predecessor.strip():
                    raise ValueError(E_EDGE_INVALID)
                if conn_type not in _NORMALIZED_TYPES:
                    raise ValueError(E_EDGE_INVALID)
                if type(lag) is not int:
                    raise ValueError(E_EDGE_INVALID)
                # SS and FF of one pair complement each other; two links of one type would contradict each other.
                if (predecessor, conn_type) in links:
                    raise ValueError(E_EDGE_INVALID)
                links.add((predecessor, conn_type))
        try:
            known = {row.activity_id for row in rows}
        except Exception:
            raise RuntimeError(E_INTERNAL) from None
        for row in rows:
            for edge in row.edges:
                predecessor = edge[0]
                try:
                    missing = predecessor not in known
                except Exception:
                    raise RuntimeError(E_INTERNAL) from None
                if missing:
                    raise ValueError(E_UNKNOWN_PREDECESSOR)
        try:
            adjacency: dict[object, list[object]] = {row.activity_id: [] for row in rows}
            indegree: dict[object, int] = {row.activity_id: 0 for row in rows}
        except Exception:
            raise RuntimeError(E_INTERNAL) from None
        for row in rows:
            successor = row.activity_id
            for edge in row.edges:
                predecessor = edge[0]
                adjacency[predecessor].append(successor)
                indegree[successor] += 1
        queue: deque[object] = deque(row.activity_id for row in rows if indegree[row.activity_id] == 0)
        visited = 0
        while queue:
            current = queue.popleft()
            visited += 1
            for successor in adjacency[current]:
                indegree[successor] -= 1
                if indegree[successor] == 0:
                    queue.append(successor)
        if visited != count:
            raise ValueError(E_CYCLE_DETECTED)
        for row in rows:
            volume = row.volume
            if isinstance(volume, bool) or not isinstance(volume, (int, float)):
                raise ValueError(E_VOLUME_INVALID)
            if not math.isfinite(volume) or volume < 0:
                raise ValueError(E_VOLUME_INVALID)
            measurement = row.measurement
            if not isinstance(measurement, str) or not measurement.strip():
                raise ValueError(E_MEASUREMENT_MISSING)
            enriched = row.enriched
            if enriched is not None:
                if not isinstance(enriched, EnrichedUnit):
                    raise ValueError(E_ENRICHED_INVALID)
                if _is_present_name(enriched.measurement) and enriched.measurement.strip() != measurement.strip():
                    raise PlanningValidationError(
                        E_MEASUREMENT_MISMATCH,
                        "source unit differs from the selected standard; unit conversion is not performed",
                    )
                distance = enriched.distance
                if distance is not None:
                    if isinstance(distance, bool) or not isinstance(distance, (int, float)):
                        raise ValueError(E_ENRICHED_INVALID)
                    if not math.isfinite(distance):
                        raise ValueError(E_ENRICHED_INVALID)
                if enriched.rank is not None and type(enriched.rank) is not int:
                    raise ValueError(E_ENRICHED_INVALID)
                for field in (enriched.code, enriched.name, enriched.measurement, enriched.category):
                    if field is not None and not isinstance(field, str):
                        raise ValueError(E_ENRICHED_INVALID)
        normalized: list[PlanningEdge] = []
        for row in rows:
            successor = row.activity_id
            for edge in row.edges:
                try:
                    normalized.append(
                        PlanningEdge(
                            predecessor_id=edge[0],
                            successor_id=successor,
                            connection_type=edge[1],
                            lag=edge[2],
                        )
                    )
                except Exception:
                    raise ValueError(E_EDGE_INVALID) from None
        return tuple(normalized)
    except ValueError:
        raise
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError(E_INTERNAL) from None


def work_context(row: PlanningRow) -> dict[str, str]:
    enriched = row.enriched
    name = enriched.name if _is_present_name(getattr(enriched, "name", None)) else row.activity_name
    measurement = enriched.measurement if _is_present_name(getattr(enriched, "measurement", None)) else row.measurement
    raw_category = getattr(enriched, "category", None)
    category = raw_category if isinstance(raw_category, str) else ""
    raw_code = getattr(enriched, "code", None)
    code = raw_code if isinstance(raw_code, str) else ""
    return {"code": code, "name": str(name), "category": category, "measurement": str(measurement)}


def _model_name_str(row: PlanningRow) -> str:
    return str({**work_context(row), "_origin": "work"})


def build_work_graph(
    rows: Sequence[PlanningRow], estimator: WorkEstimatorProtocol, *, max_rows: int = PLANNING_MAX_ROWS
) -> GraphBuildResult:
    from .work_graph_builder import build_work_graph as build

    return build(rows, estimator, max_rows=max_rows)
