
import logging

from .config import DEFAULT_CONTRACTOR_SIZE, E_INTERNAL, PLANNING_FILE_MAX_ROWS
from .contractors import proposal_from_pool
from .graph_adapter import build_work_graph
from .input_loader import load_planning_rows
from .normative_catalog import load_catalog
from .normative_estimator import NormativeWorkEstimator
from .models import ScheduleProjectRequest
from .scheduler_adapter import build_contractors

logger = logging.getLogger(__name__)


def generate_contractor(
    csv_url,
    contractor_size=DEFAULT_CONTRACTOR_SIZE,
    *,
    environ=None,
    s3_client=None,
):
    from .service import _is_domain_error, _resolve_scaler

    try:
        request = ScheduleProjectRequest(csv_url=csv_url, algorithm="heft", optimization_objective="min_time")
        scaler = _resolve_scaler(contractor_size)
        logger.info("[CONTRACTOR] op=generate size=%s — start", contractor_size)
        # Same ceiling as schedule_project_file: the pool is proposed only for projects that tool accepts.
        rows = load_planning_rows(
            request.csv_url,
            environ=environ,
            s3_client=s3_client,
            max_rows=PLANNING_FILE_MAX_ROWS,
        )
        estimator = NormativeWorkEstimator(load_catalog(environ))
        graph = build_work_graph(rows, estimator, max_rows=PLANNING_FILE_MAX_ROWS).work_graph
        proposal = proposal_from_pool(build_contractors(graph, scaler)[0])
        logger.info("[CONTRACTOR] id=%s resources=%d — proposed", proposal.id, len(proposal.resources))
        return proposal
    except (ValueError, RuntimeError) as exc:
        if _is_domain_error(exc):
            raise
        logger.error("[CONTRACTOR] op=generate — failed error_type=%s", type(exc).__name__)
        raise RuntimeError(E_INTERNAL) from None
    except Exception as exc:
        logger.error("[CONTRACTOR] op=generate — failed error_type=%s", type(exc).__name__)
        raise RuntimeError(E_INTERNAL) from None
