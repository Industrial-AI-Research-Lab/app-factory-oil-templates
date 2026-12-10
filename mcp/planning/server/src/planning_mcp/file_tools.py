"""Large-project tool: the schedule is stored in S3 and only a compact card is returned.

Same request boundary and admission rules as `schedule_project`; the bounded executor,
the admission semaphore and the deadline are the server's, injected at registration.
"""

import logging
from datetime import date

from planning_adapter import (
    ContractorSpec,
    ContractorSize,
    PlanningAlgorithm,
    PlanningObjective,
    ScheduleFileResponse,
    schedule_project_file as _schedule_project_file,
)
from planning_mcp.boundary import build_request, run_bounded

logger = logging.getLogger(__name__)


def register_file_tool(mcp, *, executor, admission, deadline_seconds):
    @mcp.tool(name="schedule_project_file")
    async def schedule_project_file(
        csv_url: str,
        algorithm: PlanningAlgorithm,
        optimization_objective: PlanningObjective,
        genetic_generations: int | None = None,
        deadline: date | None = None,
        contractors: list[ContractorSpec] | None = None,
        project_start_date: date | None = None,
        contractor_size: ContractorSize = "mid",
    ) -> ScheduleFileResponse:
        """Schedule a LARGE oil&gas field project (up to 5000 works) and store the schedule in S3.

        Returns an artifact card (artifact_id, name, format, s3 uri, size, sha256, work_count)
        and a short summary instead of the schedule itself. For small projects use
        schedule_project. Fails with E_RESULT_STORE_UNAVAILABLE when no result store is configured.

        FS, SS and FF use integer day lags for heft, heft_between, topological and randomized_topological.
        Genetic accepts FS with lag >= 0 and SS with lag 0; other links fail E_EDGE_INVALID.
        Crews and durations come from the deployment's normative catalog. Outside genetic, the catalog variant with
        the smallest total crew is fixed; genetic explores fitting variants. Automatic pools use minimum crews.
        """
        request = build_request(
            csv_url=csv_url,
            algorithm=algorithm,
            optimization_objective=optimization_objective,
            genetic_generations=genetic_generations,
            deadline=deadline,
            contractors=contractors,
            project_start_date=project_start_date,
            contractor_size=contractor_size,
        )
        logger.info(
            "[PLANNING_MCP][TOOL] tool=schedule_project_file algorithm=%s objective=%s -- start",
            request.algorithm,
            request.optimization_objective,
        )
        response = await run_bounded(
            executor,
            admission,
            deadline_seconds,
            _schedule_project_file,
            request,
            tool="schedule_project_file",
            pass_should_abort=True,
        )
        logger.info("[PLANNING_MCP][TOOL] tool=schedule_project_file -- finished")
        return response

    return schedule_project_file
