from news_broad_item_prompts import SCREENER_PROMPT, carder_prompt
from news_broad_phase_prompts import RESEARCHER_PROMPT, REVIEWER_PROMPT
from news_broad_prompts import planner_prompt
from news_broad_report_agent import report_builder

STRONG_MODEL = "openai/gpt-5.6-terra"
LIGHT_MODEL = "openai/gpt-6-luna"


def agent(name, display, description, model, tools, phases, key, steps, prompt):
    allowed_tools, mcp_tools = tools
    return {
        "_id": name,
        "name": name,
        "display_name": display,
        "description": description,
        "type": "generic",
        "agent_class": "GenericAgent",
        "model": model,
        "reasoning_effort": "low" if model == LIGHT_MODEL else "medium",
        "enabled": True,
        "exact_tool_values": True,
        "allowed_phases": phases,
        "allowed_tools": allowed_tools,
        "allowed_mcp_tools": mcp_tools,
        "allowed_delegation_targets": [],
        "output_save_key": key,
        "step_limit": steps,
        "system_prompt": prompt,
    }


def agents(catalog, taxonomy):
    return [
        agent(
            "news_brief_planner",
            "MCP: план широкого исследования",
            "Готовит brief и план запросов по каталогу сайтов, компаний и таксономии.",
            STRONG_MODEL,
            ([], []),
            ["requirements"],
            "news_brief",
            20,
            planner_prompt(catalog, taxonomy),
        ),
        agent(
            "web_screener",
            "MCP: отсев кандидатов",
            "Лёгкая модель: отсев пакета кандидатов по заголовку и фрагменту выдачи.",
            LIGHT_MODEL,
            ([], []),
            ["execution"],
            "web_candidates",
            2,
            SCREENER_PROMPT,
        ),
        agent(
            "source_carder",
            "MCP: карточка публикации",
            "Лёгкая модель: карточка одного сохранённого источника с подписанными цитатами.",
            LIGHT_MODEL,
            ([], ["d2_read_web_snapshot", "d2_sign_snapshot_quotes"]),
            ["execution"],
            "source_cards",
            6,
            carder_prompt(taxonomy),
        ),
        agent(
            "web_researcher_broad",
            "MCP: исследователь широкого snapshot",
            "Решения и события по карточкам, точечное чтение текста и финализация.",
            STRONG_MODEL,
            (
                ["attachment_presign_put"],
                ["d2_read_web_snapshot", "d2_finalize_news_research"],
            ),
            ["execution"],
            "web_research_result",
            90,
            RESEARCHER_PROMPT,
        ),
        agent(
            "web_reviewer_broad",
            "MCP: рецензент широкого snapshot",
            "Независимая проверка решений по карточкам и выборочно по полному тексту.",
            STRONG_MODEL,
            ([], ["d2_read_web_snapshot"]),
            ["qa"],
            "web_review",
            60,
            REVIEWER_PROMPT,
        ),
        report_builder(),
    ]
