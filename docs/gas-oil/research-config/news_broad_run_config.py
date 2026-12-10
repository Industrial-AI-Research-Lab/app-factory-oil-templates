RUN_CONFIG_ID = "agent-owned-models"


def run_configuration() -> dict:
    # No models map and no per-agent overrides: the resolution chain then falls
    # through to each agent's own model, so a light screener and a strong
    # researcher keep their models inside one run.
    return {
        "_id": RUN_CONFIG_ID,
        "name": "Модели агентов",
        "description": "Каждый агент работает на модели из своей карточки.",
        "short_description": "Модели задают агенты, а не запуск",
        "long_description": (
            "Конфигурация запуска без переопределения моделей: пустая карта "
            "подсистем и без per-agent настроек. Подходит для workflow, где "
            "лёгкие и сильные модели распределены по агентам "
            "(news_research_broad_mcp: web_screener и source_carder на лёгкой "
            "модели, планировщик, исследователь и ревьюер на сильной). "
            "Не выбирайте модель проекта при запуске, иначе она заменит все."
        ),
        "models": {},
        "is_default": False,
        "approval_mode": "human",
    }
