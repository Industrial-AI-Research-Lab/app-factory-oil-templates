from jinja2 import DictLoader, Environment, StrictUndefined
from markupsafe import Markup

from .graph_island import island_json
from .knowledge_calculators import COMPARE_SYMBOLS, calc_number
from .knowledge_reader_view import knowledge_view
from .news_broad_view import news_broad_view
from .reader_labels import LABELS, MISSING_TEXT, short_sha
from .reader_view import news_view

SHARED_FILES = {
    "reader/macros.html.j2": "reader/macros.html.j2",
    "reader/print.css": "reader/print.css",
    "reader/screen.css": "reader/screen.css",
    "reader/explore.js": "reader/explore.js",
}
READER_FILES = {
    ("news", "1.2.0"): {
        "template.html.j2": "reader/news.html.j2",
        "template.print.html.j2": "reader/news.print.html.j2",
        **SHARED_FILES,
    },
    ("news", "1.3.0"): {
        "template.html.j2": "reader/news-broad.html.j2",
        "template.print.html.j2": "reader/news-broad.print.html.j2",
        "reader/macros.html.j2": "reader/macros.html.j2",
        "reader/print.css": "reader/print.css",
        "reader/screen.css": "reader/screen-broad.css",
        "reader/explore.js": "reader/explore-broad.js",
        "reader/news-cards.html.j2": "reader/news-cards.html.j2",
        "reader/news-cards.print.html.j2": "reader/news-cards.print.html.j2",
        "reader/cards.css": "reader/news-cards.css",
        "reader/cards_print.css": "reader/news-cards.print.css",
        "reader/cards.js": "reader/news-cards.js",
    },
    ("knowledge", "1.3.0"): {
        "template.html.j2": "reader/knowledge.html.j2",
        "template.print.html.j2": "reader/knowledge.print.html.j2",
        **SHARED_FILES,
    },
    ("knowledge", "1.4.0"): {
        "template.html.j2": "reader/knowledge-1.4/knowledge.html.j2",
        "template.print.html.j2": "reader/knowledge-1.4/knowledge.print.html.j2",
        "reader/macros.html.j2": "reader/macros.html.j2",
        "reader/macros14.html.j2": "reader/knowledge-1.4/macros14.html.j2",
        "reader/print.css": "reader/knowledge-1.4/print.css",
        "reader/screen.css": "reader/knowledge-1.4/screen.css",
        "reader/explore.js": "reader/knowledge-1.4/explore.js",
        "reader/graph.js": "reader/knowledge-1.4/graph.js",
        "reader/calc_formula.js": "reader/knowledge-1.4/calc_formula.js",
        "reader/calc.js": "reader/knowledge-1.4/calc.js",
    },
}
ASSETS = (
    "reader/print.css",
    "reader/screen.css",
    "reader/explore.js",
    "reader/graph.js",
    "reader/cards.css",
    "reader/cards_print.css",
    "reader/cards.js",
    "reader/calc_formula.js",
    "reader/calc.js",
)
VIEWS = {"news": news_view, "knowledge": knowledge_view, "news-broad": news_broad_view}


def reader_files(template_id, template_version):
    return READER_FILES[(template_id, template_version)]


def reader_html(files, data, style, family, medium, variant="reader"):
    texts = {name: payload.decode("utf-8") for name, payload in files.items()}
    environment = Environment(
        loader=DictLoader(texts), undefined=StrictUndefined, autoescape=True
    )
    environment.filters["short_sha"] = short_sha
    environment.filters["island_json"] = island_json
    environment.filters["calc_number"] = calc_number
    environment.globals["compare_symbols"] = COMPARE_SYMBOLS
    name = "template.print.html.j2" if medium == "print" else "template.html.j2"
    presentation = data["presentation"]
    key = family if variant == "reader" else f"{family}-{variant}"
    return environment.get_template(name).render(
        data=data,
        p=presentation,
        view=VIEWS[key](presentation),
        style=style,
        labels=LABELS,
        missing=MISSING_TEXT,
        assets={
            key.split("/")[-1].replace(".", "_"): Markup(texts[key])
            for key in ASSETS
            if key in texts
        },
    )
