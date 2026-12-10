import io
import json
from pathlib import Path

from app.rendering.render import render_bytes
from pypdf import PdfReader


def test_news_exports_display_search_date_provenance():
    data = json.loads((Path(__file__).parent / "fixtures/news.json").read_text())
    data["sources"][0].update(
        published_date=None,
        search_published_date="2026-09-10",
        selected_published_date="2026-09-10",
        date_basis="search",
        date_limitation="Search metadata is less reliable than the extracted page.",
    )
    rendered = render_bytes(data, "news", "1.0.0", ["json", "html", "csv", "pdf"])
    for fmt, item in rendered.formats.items():
        assert item.status == "generated", (fmt, item.error)
        if fmt == "pdf":
            text = "\n".join(
                page.extract_text()
                for page in PdfReader(io.BytesIO(item.payload)).pages
            )
        else:
            text = item.payload.decode("utf-8-sig")
        text = " ".join(text.split())
        assert "2026-09-10" in text
        assert "Search metadata is less reliable" in text
    source = json.loads(rendered.formats["json"].payload)["sources"][0]
    assert source["published_date"] is None
    assert source["date_basis"] == "search"


def test_news_rejects_inconsistent_search_date_metadata():
    import pytest
    from app.errors import ReportError

    data = json.loads((Path(__file__).parent / "fixtures/news.json").read_text())
    data["sources"][0].update(
        published_date=None,
        search_published_date="2026-09-10",
        selected_published_date="2026-09-11",
        date_basis="search",
        date_limitation="Search metadata is less reliable than the extracted page.",
    )
    with pytest.raises(ReportError) as error:
        render_bytes(data, "news", "1.0.0", ["json"])
    assert error.value.code == "INVALID_INPUT"
