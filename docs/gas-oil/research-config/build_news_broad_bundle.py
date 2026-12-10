from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The generator modules take limits and node names from src/research, so the
# bundle cannot drift from the runtime that binds it.
sys.path[:0] = [str(HERE), str(HERE.parents[2] / "src")]

from news_broad_agents import agents  # noqa: E402
from news_broad_workflow import edges, nodes  # noqa: E402
from news_broad_run_config import run_configuration  # noqa: E402

DATA = HERE / "terminology"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def workflow(catalog):
    graph = nodes(catalog)
    return {
        "_id": "news_research_broad_mcp",
        "name": "news_research_broad_mcp",
        "display_name": "MCP: широкое исследование новостей",
        "description": "Утверждённый план запросов → discovery без LLM → отсев пакетами "
        "лёгкой моделью → snapshot до 160 источников → карточки публикаций → второй раунд "
        "по сущностям карточек → решения по карточкам → review → одна коррекция → "
        "canonical result → news 1.3.0.",
        "execution_mode": "static",
        "max_iterations": 120,
        "run_timeout_seconds": 14400,
        "is_default": False,
        "prompts": [
            {
                "name": "Цифровое моделирование и оптимизация активов",
                "text": "Исследуй новости по теме цифрового моделирования и оптимизации "
                "нефтегазовых активов за указанный период. Подготовь brief и план запросов "
                "на русском и английском по подтемам и отраслевым сайтам. После "
                "согласования собери snapshot источников, составь карточки публикаций, "
                "проведи независимый review и подготовь JSON, HTML, CSV и PDF.",
            }
        ],
        "nodes": graph,
        "edges": edges(graph),
    }


def main():
    catalog = load(DATA / "news-source-catalog.json")
    taxonomy = load(DATA / "news-taxonomy.json")
    built_agents = agents(catalog, taxonomy)
    built_workflow = workflow(catalog)
    dump(HERE / "news-broad-agents.json", {"agents": built_agents})
    dump(HERE / "news-research-broad-workflow.json", built_workflow)
    dump(
        HERE.parent / "mcp-config-bundle-broad.json",
        {
            "version": 1,
            "exported_from": "research-mcp-source",
            "items": {
                "agents": built_agents,
                "workflows": [built_workflow],
                "tools": [],
                "run_configurations": [run_configuration()],
                "a2a_servers": [],
            },
        },
    )


if __name__ == "__main__":
    main()
