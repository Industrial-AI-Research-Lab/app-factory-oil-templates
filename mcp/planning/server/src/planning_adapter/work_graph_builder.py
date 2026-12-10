
from .config import E_INTERNAL, PLANNING_MAX_ROWS
from .graph_adapter import (
    GraphBuildResult,
    WorkEstimatorProtocol,
    _HISTORY_COLUMNS,
    _model_name_str,
    validate_planning_rows,
)


def build_work_graph(rows, estimator, *, max_rows=PLANNING_MAX_ROWS):
    """Wire validated planning rows into SAMPO's CSVParser and return the WorkGraph.

    Row validation and the returned edges belong to `graph_adapter`; this module only
    feeds the parser. Raises `E_INTERNAL` for a foreign estimator or an unexpected parser failure.
    """
    if estimator is None or not isinstance(estimator, WorkEstimatorProtocol):
        raise RuntimeError(E_INTERNAL)
    edges = validate_planning_rows(rows, max_rows=max_rows)
    # SAMPO reads meaning into ids: a predecessor `1.2` becomes `1`, commas split, `_stage_` marks a part of a work.
    token_by_id = {row.activity_id: f"w{position}" for position, row in enumerate(rows)}
    frame_rows = [
        {
            "activity_id": token_by_id[row.activity_id],
            "activity_name": row.activity_name,
            "volume": row.volume,
            "predecessor_ids": ",".join(token_by_id[edge[0]] for edge in row.edges),
            "connection_types": ",".join(edge[1] for edge in row.edges),
            "lags": ",".join(str(edge[2]) for edge in row.edges),
            "priority": position + 1,
            "model_name": _model_name_str(row),
        }
        for position, row in enumerate(rows)
    ]
    try:
        import pandas as pd
        from sampo.userinput import CSVParser

        works_info = CSVParser.read_graph_info(
            project_info=pd.DataFrame(frame_rows),
            history_data=pd.DataFrame(columns=list(_HISTORY_COLUMNS)),
            all_connections=True,
            change_connections_info=False,
        )
        graph = CSVParser.work_graph(works_info=works_info, work_resource_estimator=estimator)
        return GraphBuildResult(
            work_graph=graph, edges=edges, activity_ids={token: activity_id for activity_id, token in token_by_id.items()}
        )
    except (ValueError, RuntimeError):
        raise
    except Exception:
        raise RuntimeError(E_INTERNAL) from None
