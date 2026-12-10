import hashlib
from pathlib import Path

import pytest
from reader_support import (
    KNOWLEDGE,
    fixture_json,
    html_1_4,
    knowledge_sources,
    news_sources,
    render_sources,
    sources_1_4,
)

PINS = Path(__file__).parent / "fixtures" / "pins"


def _sha(payload):
    return hashlib.sha256(payload.replace(b"\r\n", b"\n")).hexdigest()


async def _knowledge_html():
    _, uploads = await render_sources(
        "knowledge",
        "1.3.0",
        knowledge_sources(),
        ("html",),
        envelope={"answers": fixture_json(KNOWLEDGE / "answers.json")},
    )
    return uploads["/report.html"]


async def _news_html():
    _, uploads = await render_sources("news", "1.2.0", news_sources(), ("html",))
    return uploads["/report.html"]


@pytest.mark.asyncio
async def test_knowledge_1_3_0_html_is_pinned_lf_normalized():
    assert (
        _sha(await _knowledge_html())
        == (PINS / "knowledge-1.3.0.html.sha256").read_text().strip()
    )


@pytest.mark.asyncio
async def test_knowledge_1_4_0_html_matches_pin():
    html = (await html_1_4(sources_1_4())).encode("utf-8")
    assert _sha(html) == (PINS / "knowledge-1.4.0.html.sha256").read_text().strip()


@pytest.mark.asyncio
async def test_news_1_2_0_html_is_pinned_lf_normalized():
    assert (
        _sha(await _news_html())
        == (PINS / "news-1.2.0.html.sha256").read_text().strip()
    )


@pytest.mark.asyncio
async def test_pinned_renders_are_deterministic():
    assert _sha(await _knowledge_html()) == _sha(await _knowledge_html())
