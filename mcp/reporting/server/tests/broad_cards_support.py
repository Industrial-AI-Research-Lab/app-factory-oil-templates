import json

import lxml.html
from app.rendering.reader_render import reader_html
from app.rendering.render import load_template, normalize_input
from app.rendering.source_reports import build_source_report
from news_support import COMPANIES, broad_news_document
from reader_support import ENVELOPE, render_sources

RELEVANCE = ("relevant", "marginal", "off_topic")
FAILURE_CODES = (
    "PROVIDER_FAILED",
    "PROVIDER_TIMEOUT",
    "PROVIDER_UNAVAILABLE",
    "PROVIDER_RESPONSE_INVALID",
    "PROVIDER_RESPONSE_TOO_LARGE",
    "SOURCE_TOO_LARGE",
)
RECEIPT = "v1." + "Q" * 43


def card(source_id, index):
    return {
        "source_id": source_id,
        "relevance": RELEVANCE[index % 3],
        "summary": f"Краткое содержание публикации {index}. Испытание на месторождении.",
        "keywords": [f"ключ {index % 7}", "Нефтеотдача", "ПНП"],
        "entities": {
            "companies": [COMPANIES[index % len(COMPANIES)]],
            "products": ["Цифровой двойник"],
            "objects": [],
            "technologies": ["машинное обучение"],
        },
        "dates_in_text": ["2026-06"],
        "category_hint": None if index % 2 else "production-modeling",
        "event_hint": (
            {"present": True, "description": "Испытание завершено"}
            if index % 3 == 0
            else {"present": False, "description": None}
        ),
        "limitations": ["Мало технических деталей"] if index % 4 == 0 else [],
    }


SUMMARY_SENTENCE = (
    "Компания сообщила о завершении опытно-промышленных испытаний системы "
    "предиктивной аналитики на кустовой площадке месторождения. "
)
MAX_SUMMARY_CHARS = 700


def detailed_card(source_id, index):
    """A card at the edge of Domain MCP's card limits (`news/cards.py`): the
    longest summary it accepts and several terms in every entity list."""
    summary = (f"Публикация {index}. " + SUMMARY_SENTENCE * 6)[: MAX_SUMMARY_CHARS - 10]
    return {
        **card(source_id, index),
        "summary": summary.rstrip(),
        "keywords": [
            f"ключ {index % 7}",
            "Нефтеотдача",
            "ПНП",
            "цифровой двойник",
            "предиктивная аналитика",
            "механизированная добыча",
            "УЭЦН",
            "кустовая площадка",
        ],
        "entities": {
            "companies": [COMPANIES[index % len(COMPANIES)], "Цифра", "Газпром нефть"],
            "products": ["Цифровой двойник", "Платформа ZIIoT"],
            "objects": ["Приобское месторождение", "кустовая площадка 12"],
            "technologies": ["машинное обучение", "IIoT", "предиктивная аналитика"],
        },
        "limitations": ["Нет количественных результатов испытаний"],
    }


def signed(item, start=0):
    quote = item["quote"]
    return {**item, "start": start, "end": start + len(quote), "quote_receipt": RECEIPT}


def discovery_round(number, raw_rows, unique_rows, dropped, returned):
    return {
        "request_id": f"disc-{number}",
        "plan_sha256": "c" * 64,
        "raw_rows": raw_rows,
        "unique_rows": unique_rows,
        "returned": returned,
        "dropped_out_of_window": dropped,
        "per_query": [
            {"id": "q01", "rows": raw_rows, "new_rows": unique_rows, "failed": None}
        ],
    }


ROUNDS = [discovery_round(1, 300, 140, 90, 120), discovery_round(2, 60, 30, 10, 25)]


def cards_document(publications=60, events=30, carded=None, make_card=None, **changes):
    """A finalized v2 document: cards for the first `carded` publications,
    two discovery rounds, a failure per transport code and signed evidence."""
    document = broad_news_document(publications=publications, events=events)
    carded = publications if carded is None else carded
    publication_rows = document["publications"]
    document["cards"] = sorted(
        (
            (make_card or card)(p["source_id"], i)
            for i, p in enumerate(publication_rows[:carded])
        ),
        key=lambda item: item["source_id"],
    )
    document["statistics"]["card_count"] = len(document["cards"])
    for index, publication in enumerate(publication_rows):
        if publication["evidence"] and index % 2 == 0:
            publication["evidence"] = [
                {"source_id": publication["source_id"], **signed(item)}
                for item in publication["evidence"]
            ]
    for index, event in enumerate(document["events"]):
        if index % 2 == 0:
            event["evidence"] = [signed(item) for item in event["evidence"]]
    document["source_bundle"]["failures"] = [
        {"url": f"https://lost.example/{code.lower()}", "code": code, "detail": "d"}
        for code in FAILURE_CODES
    ]
    document["discovery"].update(
        returned=145,
        dropped_out_of_window=100,
        screened_selected=110,
        screened_rejected=35,
        rounds=[dict(item) for item in ROUNDS],
        per_domain_group=[
            {"group": "ru-industry-media", "saved": 24, "included": 18},
            {"group": "custom-group", "saved": 3, "included": 1},
        ],
    )
    document.update(changes)
    return document


async def render_cards(document, formats=("html",)):
    _, uploads = await render_sources("news", "1.3.0", [(None, document)], formats)
    return uploads


async def html_tree(document):
    uploads = await render_cards(document)
    return lxml.html.fromstring(uploads["/report.html"].decode("utf-8"))


def text_of(element):
    return " ".join(element.text_content().split())


def print_tree(document):
    artifacts = [{"role": None, "sha256": "0" * 64, "document": document}]
    report = build_source_report(ENVELOPE, "news", artifacts, None, "1.3.0")
    _, data = normalize_input(report, "news")
    style, files = load_template("news", "1.3.0")
    page = reader_html(files, data, json.loads(style), "news", "print", "broad")
    return lxml.html.fromstring(page)
