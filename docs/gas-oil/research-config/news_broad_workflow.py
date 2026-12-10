import news_broad_base_checks as base_checks
import news_broad_base_results as base_results
from news_broad_result_validators import (
    final_result_ready,
    report_ready,
    research_ready,
    review_ready,
)
from news_broad_schemas import card_schema, screen_answer_schema
from news_broad_validators import (
    brief_ready,
    candidates_ready,
    cards_ready,
    discovery_ready,
    snapshot_ready,
)
from research.broad_bindings import BRIEF_GATE

DOMAIN_RESEARCH_SERVER = "domain_research_mcp"
APPROVED = ["user_prompt", "news_brief", "workflow_approval", "conversation_history"]


def phase(node_id, label, phase_label, task_type, agent_type, io, description, limits):
    reads, writes = io
    retries, repairs = limits
    node = {
        "id": node_id,
        "type": "phase",
        "phase_label": phase_label,
        "label": label,
        "task_type": task_type,
        "description": f"task_type={task_type}. {description}",
        "agent_selection": "direct",
        "agent_type": agent_type,
        "reads": reads,
        "writes": writes,
        "max_retries": retries,
    }
    if repairs is not None:
        node["max_output_repairs"] = repairs
    return node


def tool(node_id, label, operation, binding, reads, writes, description):
    return {
        "id": node_id,
        "type": "tool",
        "phase_label": "execution",
        "label": label,
        "operation": operation,
        "server": DOMAIN_RESEARCH_SERVER,
        "binding": binding,
        "description": description,
        "reads": reads,
        "writes": [writes],
    }


def screen(node_id, label, binding):
    return {
        "id": node_id,
        "type": "map",
        "phase_label": "execution",
        "label": label,
        "task_type": "news_broad_screen",
        "binding": binding,
        "description": "task_type=news_broad_screen. Отсей пакет кандидатов по заголовку и "
        "фрагменту выдачи: каждый source_id пакета — ровно в selected или в rejected с "
        "причиной.",
        "agent_selection": "direct",
        "agent_type": "web_screener",
        "reads": ["news_brief"],
        "items_from": "web_discovery.candidates",
        "batch_size": 20,
        "concurrency": 4,
        "max_item_attempts": 3,
        "item_checks": [
            {
                "kind": "json_schema",
                "key": "item",
                "json_schema": screen_answer_schema(),
            }
        ],
        "writes": ["web_candidates"],
    }


def card(node_id, label, binding):
    return {
        "id": node_id,
        "type": "map",
        "phase_label": "execution",
        "label": label,
        "task_type": "news_broad_card",
        "binding": binding,
        "description": "task_type=news_broad_card. Прочитай один сохранённый источник и "
        "верни его карточку: сводку, ключевые слова, сущности, даты, подсказки категории и "
        "события и до четырёх подписанных цитат.",
        "agent_selection": "direct",
        "agent_type": "source_carder",
        "reads": ["news_brief"],
        "items_from": "web_snapshot.snapshot.new_source_ids",
        "batch_size": 1,
        "concurrency": 6,
        "max_item_attempts": 3,
        "max_output_repairs": 2,
        "item_checks": [
            {"kind": "json_schema", "key": "item", "json_schema": card_schema()}
        ],
        "writes": ["source_cards"],
    }


def discover(node_id, label, binding):
    return tool(
        node_id,
        label,
        "discover_web_sources",
        binding,
        ["news_brief", "workflow_approval", "web_candidates", "source_cards"],
        "web_discovery",
        "AppFactory вызывает discover_web_sources по утверждённому плану; второй раунд "
        "добавляет имена из карточек первого и исключает уже отсеянные источники, а без "
        "snowball_round или при полном отборе пропускается.",
    )


def snapshot(node_id, label, binding):
    return tool(
        node_id,
        label,
        "snapshot_web_sources",
        binding,
        ["news_brief", "workflow_approval", "web_candidates", "web_snapshot"],
        "web_snapshot",
        "AppFactory сохраняет отобранные источники одним snapshot_web_sources; второй раунд "
        "копирует сохранённые источники первого и извлекает только новые.",
    )


def strong_phases():
    snapshot_reads = [*APPROVED, "web_snapshot", "source_cards"]
    return [
        phase(
            "research_snapshot",
            "Решения и события по карточкам",
            "execution",
            "news_broad_research",
            "web_researcher_broad",
            (snapshot_reads, ["web_research_result"]),
            "Реши по карточкам, по одной публикации на каждый источник снимка, и собери "
            "события; полный текст читай точечно для кандидатов на включение. Не вызывай "
            "finalize_news_research.",
            (2, 2),
        ),
        research_ready(base_checks.research_ready()),
        phase(
            "review_snapshot",
            "Независимая проверка",
            "qa",
            "news_broad_review",
            "web_reviewer_broad",
            ([*snapshot_reads, "web_research_result"], ["web_review"]),
            "Проверь решения и события по карточкам и выборочно по полному тексту; верни "
            "findings, date_assessments и reviewed_events.",
            (2, 2),
        ),
        review_ready(base_checks.review_ready()),
        phase(
            "finalize_news",
            "Коррекция и финализация",
            "execution",
            "news_broad_finalize",
            "web_researcher_broad",
            (
                [*APPROVED, "web_snapshot", "web_research_result", "web_review"],
                ["web_final_result"],
            ),
            "Не более одной коррекции по findings; PUT news-result.json и "
            "finalize_news_research с decisions и critique. Верни final_result и "
            "report_data.",
            (2, 2),
        ),
        final_result_ready(base_results.final_result_ready()),
        phase(
            "render_news_report",
            "Файлы широкого отчёта",
            "output",
            "news_broad_render_report",
            "report_builder",
            (["user_prompt", "news_brief", "web_final_result"], ["report_result"]),
            base_results.RENDER_DESCRIPTION,
            (2, None),
        ),
        report_ready(base_results.report_ready()),
    ]


def nodes(catalog):
    return [
        {"id": "start", "type": "start"},
        phase(
            "prepare_brief",
            "Постановка широкого исследования",
            "requirements",
            "news_broad_prepare_brief",
            "news_brief_planner",
            (["user_prompt", "conversation_history"], ["news_brief"]),
            "Сформируй brief с query_plan из 6–24 запросов по подтемам и группам сайтов "
            "каталога; не выполняй поиск. query — первый запрос плана.",
            (3, 2),
        ),
        brief_ready(base_checks.brief_ready(), catalog),
        {
            "id": BRIEF_GATE,
            "type": "approval_gate",
            "label": "Утвердить план исследования",
            "show_keys": ["news_brief"],
        },
        discover(
            "discover_candidates", "Поиск кандидатов по плану", "news_broad_discover"
        ),
        discovery_ready(),
        screen("screen_candidates", "Отсев кандидатов", "news_broad_screen"),
        candidates_ready("candidates_ready"),
        snapshot("snapshot_sources", "Снимок источников", "news_broad_snapshot"),
        snapshot_ready("snapshot_ready"),
        card("card_sources", "Карточки публикаций", "news_broad_card"),
        cards_ready("cards_ready"),
        discover(
            "discover_round2", "Второй раунд поиска", "news_broad_discover_round2"
        ),
        screen("screen_round2", "Отсев второго раунда", "news_broad_screen_round2"),
        candidates_ready("candidates_ready_2"),
        snapshot(
            "snapshot_round2", "Снимок второго раунда", "news_broad_snapshot_round2"
        ),
        snapshot_ready("snapshot_ready_2"),
        card("card_round2", "Карточки второго раунда", "news_broad_card_round2"),
        cards_ready("cards_ready_2"),
        *strong_phases(),
        base_results.publish_report(),
        {"id": "end", "type": "end"},
    ]


# A validator after a tool node has no rejected edge: AppFactory fills the tool's
# whole output, so a rejection is a bound-field failure that fails the run, and
# re-entering the tool would only repeat the reused call.
RETRIED_BY = {
    "brief_ready": "prepare_brief",
    "candidates_ready": "screen_candidates",
    "cards_ready": "card_sources",
    "candidates_ready_2": "screen_round2",
    "cards_ready_2": "card_round2",
    "research_ready": "research_snapshot",
    "review_ready": "review_snapshot",
    "final_result_ready": "finalize_news",
    "report_ready": "render_news_report",
    BRIEF_GATE: "prepare_brief",
}


def edges(graph):
    result = []
    for node, following in zip(graph, graph[1:]):
        edge = {"from": node["id"], "to": following["id"]}
        if node["type"] in ("validator", "approval_gate"):
            edge["condition"] = "approved"
        result.append(edge)
        if node["id"] in RETRIED_BY:
            result.append(
                {
                    "from": node["id"],
                    "to": RETRIED_BY[node["id"]],
                    "condition": "rejected",
                }
            )
    return result
