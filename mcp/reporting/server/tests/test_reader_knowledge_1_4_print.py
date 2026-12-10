import io
import json

import pytest
from app.rendering.knowledge_print_view import print_view
from app.rendering.source_reports import build_source_report
from pypdf import PdfReader
from reader_support import (
    COLLECTION,
    ENVELOPE,
    KNOWLEDGE,
    fixture_json,
    pdf_1_4,
    render_sources,
    requires_weasyprint,
    without,
)

CAP_NOTE = "Показаны первые 200 строк из"
REFS_NOTE = "Показаны фрагменты, на которые ссылается напечатанное содержимое:"
ANSWERS = fixture_json(KNOWLEDGE / "answers.json")


def _fragment(index):
    return ("source-a" if index % 2 == 0 else "source-b", f"{index:064x}")


def _with_refs(document, rows):
    refs = sorted({(r["source_id"], r["fragment_id"]) for r in rows})
    document["rows"] = rows
    document["source_refs"] = [{"source_id": s, "fragment_id": f} for s, f in refs]
    return document


def relations(count, fragments=100):
    document = fixture_json(KNOWLEDGE / "fact-graph.json")
    template = document["rows"][0]
    rows = []
    for index in range(count):
        source_id, fragment_id = _fragment(index % fragments)
        rows.append(
            {
                **template,
                "relation_id": f"relation:{index}",
                "source_node_id": f"recipe:{index % 2500}",
                "target_node_id": f"component:{index}",
                "source_id": source_id,
                "fragment_id": fragment_id,
            }
        )
    return _with_refs(document, rows)


def observations(count, fragments=100):
    document = fixture_json(KNOWLEDGE / "observations.json")
    templates = document["rows"]
    rows = []
    for index in range(count):
        template = templates[index % len(templates)]
        conditions = json.loads(template["conditions_json"])
        conditions = {k: (20 + index % 60 if v else v) for k, v in conditions.items()}
        source_id, fragment_id = _fragment(index % fragments)
        rows.append(
            {
                **template,
                "observation_id": f"observation:{index}",
                "subject_node_id": f"recipe:{index % 2500}",
                "value_json": json.dumps(round(index % 97 / 3, 2)),
                "conditions_json": json.dumps(conditions),
                "source_id": source_id,
                "fragment_id": fragment_id,
            }
        )
    return _with_refs(document, rows)


def query_rows(count, cite_first_ref_last=False):
    document = fixture_json(KNOWLEDGE / "query-1.json")
    originals = document["rows"]
    extra = [
        {**originals[0], "fragment_id": fragment_id, "source_id": source_id}
        for source_id, fragment_id in map(_fragment, range(count - len(originals)))
    ]
    if cite_first_ref_last:
        extra[-1] = dict(originals[0])
    return _with_refs(document, originals + extra)


def sized_sources(relation_count, observation_count, row_count, fragments=100):
    return [
        (None, query_rows(row_count)),
        *without("fact_graph", "observations")[1:],
        ("fact_graph", relations(relation_count, fragments)),
        ("observations", observations(observation_count, fragments)),
    ]


def presentation_of(sources):
    artifacts = [
        {"role": role, "sha256": f"{index:064x}", "document": document}
        for index, (role, document) in enumerate(sources)
    ]
    envelope = {**ENVELOPE, "answers": ANSWERS}
    report = build_source_report(envelope, "knowledge", artifacts, COLLECTION, "1.4.0")
    return report["presentation"]


def printed_citations(printed, presentation):
    rows = [
        *printed["edges"],
        *printed["observations"],
        *printed["gaps"],
        *(p for points in printed["twins"].values() for p in points),
        *(r for rows in printed["query_rows"].values() for r in rows),
    ]
    cited = {row["ref_number"] for row in rows}
    cited |= {n for a in presentation["answers"] for n in a["ref_numbers"]}
    return cited - {None}


def test_print_appendix_holds_exactly_the_fragments_printed_rows_cite():
    presentation = presentation_of(sized_sources(250, 250, 2, fragments=5000))
    printed = print_view(presentation)
    numbers = [ref["number"] for ref in printed["refs"]]
    assert numbers == sorted(printed_citations(printed, presentation))
    unprinted = next(
        ref["number"]
        for ref in presentation["refs"]
        if ref["fragment_id"] == f"{249:064x}"
    )
    assert unprinted not in numbers
    assert len(numbers) < len(presentation["refs"])


def test_print_appendix_of_a_small_report_keeps_every_fragment():
    presentation = presentation_of(sized_sources(2, 6, 2))
    assert print_view(presentation)["refs"] == presentation["refs"]


def test_answer_citing_a_row_past_the_cap_is_flagged():
    sources = sized_sources(2, 6, 2)
    sources[0] = (None, query_rows(250, cite_first_ref_last=True))
    flags = print_view(presentation_of(sources))["rows_beyond_cap"]
    assert flags[1] is True
    assert print_view(presentation_of(sized_sources(2, 6, 2)))["rows_beyond_cap"] == {
        1: False,
        2: False,
    }


def pdf_links(payload):
    reader = PdfReader(io.BytesIO(payload))
    targets = [
        annot.get_object().get("/Dest")
        for page in reader.pages
        for annot in page.get("/Annots", []) or []
    ]
    return [t for t in targets if isinstance(t, str)], set(reader.named_destinations)


@requires_weasyprint
@pytest.mark.asyncio
async def test_print_fragment_links_resolve_and_the_appendix_says_what_it_shows():
    sources = sized_sources(250, 250, 2, fragments=5000)
    shown = len(print_view(presentation_of(sources))["refs"])
    total = len(presentation_of(sources)["refs"])
    _, uploads = await render_sources(
        "knowledge", "1.4.0", sources, ("pdf",), envelope={"answers": ANSWERS}
    )
    links, names = pdf_links(uploads["/report.pdf"])
    assert [link for link in links if link.startswith("ref-")]
    assert set(links) <= names
    text, _ = await pdf_1_4(sources)
    assert f"{REFS_NOTE} {shown} из {total}." in text


@requires_weasyprint
@pytest.mark.asyncio
async def test_print_answer_sentence_names_the_cap_when_a_cited_row_is_past_it():
    sources = sized_sources(2, 6, 2)
    sources[0] = (None, query_rows(250, cite_first_ref_last=True))
    text, _ = await pdf_1_4(sources)
    assert (
        "строки с номером до 200 приведены в приложении А, "
        "остальные — в HTML и report.json."
    ) in text


@requires_weasyprint
@pytest.mark.asyncio
async def test_print_tables_past_the_limit_end_with_a_note():
    text, _ = await pdf_1_4(sized_sources(201, 201, 201))
    assert text.count(f"{CAP_NOTE} 201; полный список — в HTML и report.json.") == 3
    assert "Показаны первые 50 строк из 135;" in text


@requires_weasyprint
@pytest.mark.asyncio
async def test_print_tables_of_exactly_the_limit_have_no_note():
    text, _ = await pdf_1_4(sized_sources(200, 200, 200))
    assert CAP_NOTE not in text
    assert "Строка 200" in text


@requires_weasyprint
@pytest.mark.asyncio
async def test_print_gaps_table_past_the_limit_ends_with_a_note():
    text, _ = await pdf_1_4(sized_sources(2, 1206, 2))
    assert text.count(f"{CAP_NOTE} 201;") == 1
    assert f"{CAP_NOTE} 1206;" in text


@requires_weasyprint
@pytest.mark.asyncio
async def test_print_scale_5000_rows_stays_within_budget():
    response, uploads = await render_sources(
        "knowledge",
        "1.4.0",
        sized_sources(5000, 5000, 2, fragments=5000),
        ("pdf",),
        envelope={"answers": fixture_json(KNOWLEDGE / "answers.json")},
    )
    pages = len(PdfReader(io.BytesIO(uploads["/report.pdf"])).pages)
    assert pages <= 40
    assert set(response.facet_sha256s) == {"observations", "coverage", "schema_counts"}


def rows_with_long_fragment_text(count, length):
    document = query_rows(count)
    words = "Some marine microbes produce glycolipids in saline conditions "
    text = (words * (length // len(words) + 1))[:length]
    document["columns"] = [*document["columns"], "fragment_text"]
    document["rows"] = [{**row, "fragment_text": text} for row in document["rows"]]
    return document


@requires_weasyprint
@pytest.mark.asyncio
async def test_print_long_row_values_render_within_a_short_deadline():
    response, uploads = await render_sources(
        "knowledge",
        "1.4.0",
        [(None, rows_with_long_fragment_text(20, 6000)), *without()[1:]],
        ("pdf",),
        envelope={"answers": fixture_json(KNOWLEDGE / "answers.json")},
        render_deadline_seconds=30,
    )
    assert response.formats["pdf"].status == "ready"
    assert PdfReader(io.BytesIO(uploads["/report.pdf"])).pages
