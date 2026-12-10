import copy
import json
from pathlib import Path

from app.rendering.news_presentation import news_presentation

FIXTURES = Path(__file__).parent / "fixtures"


def nasa():
    return json.loads((FIXTURES / "news-result-nasa.json").read_text(encoding="utf-8"))


def event_of(document, number=1):
    return news_presentation(document)["events"][number - 1]


def test_event_evidence_stays_structured_with_numbered_sources():
    event = event_of(nasa())

    assert [item["source_number"] for item in event["evidence"]] == [1, 2]
    assert event["evidence"][0]["quote"].startswith("The DART spacecraft will")
    assert event["source_numbers"] == [1, 2]
    assert event["time"] == "2022-09-26"


def test_sources_are_numbered_in_order_of_first_citation():
    document = nasa()
    document["publications"].reverse()

    sources = news_presentation(document)["sources"]

    assert [source["title"][:4] for source in sources] == ["DART", "NASA"]
    assert [source["number"] for source in sources] == [1, 2]


def test_long_quote_preview_is_a_verbatim_prefix_cut_at_a_word():
    evidence = event_of(nasa())["evidence"][1]

    assert evidence["truncated"] is True
    assert evidence["quote"].startswith(evidence["preview"])
    assert len(evidence["preview"]) <= 280
    assert not evidence["preview"].endswith(" ")


def test_short_quote_is_not_marked_truncated():
    evidence = event_of(nasa())["evidence"][0]

    assert evidence["truncated"] is False
    assert evidence["preview"] == evidence["quote"]


def test_missing_companies_and_adoption_are_reported_as_unspecified():
    event = event_of(nasa())

    assert event["companies"] is None
    assert event["adoption"] is None


def test_recorded_companies_and_adoption_keep_their_source_evidence():
    document = nasa()
    source_id = document["events"][0]["source_ids"][1]
    document["events"][0]["companies"] = [
        {"name": "NASA", "role": "developer", "source_id": source_id, "quote": "q"}
    ]
    document["events"][0]["adoption"] = {
        "stage": "pilot",
        "source_id": source_id,
        "quote": "p",
    }

    event = event_of(document)

    assert event["companies"] == [
        {"name": "NASA", "role": "developer", "source_number": 2, "quote": "q"}
    ]
    assert event["adoption"] == {"stage": "pilot", "source_number": 2, "quote": "p"}


def test_recorded_empty_company_list_differs_from_a_missing_one():
    document = nasa()
    document["events"][0]["companies"] = []

    assert event_of(document)["companies"] == []


def test_only_http_links_become_source_urls():
    document = nasa()
    document["publications"][0]["url"] = "javascript:alert(1)"

    sources = news_presentation(document)["sources"]
    unsafe = next(
        s for s in sources if s["source_id"] == document["publications"][0]["source_id"]
    )

    assert unsafe["url"] is None
    assert unsafe["domain"] is None


def test_source_domain_is_the_url_host():
    sources = news_presentation(nasa())["sources"]

    assert {source["domain"] for source in sources} == {
        "nightsky.jpl.nasa.gov",
        "www.nasa.gov",
    }


def test_decision_counts_cover_every_publication():
    document = nasa()
    document["publications"][1]["decision"] = "exclude"

    counts = news_presentation(document)["counts"]

    assert counts == {
        "publications": 2,
        "include": 1,
        "exclude": 1,
        "uncertain": 0,
        "events": 1,
        "unresolved_notes": 0,
    }


def test_result_limitations_include_extraction_failures():
    document = nasa()
    document["limitations"] = ["Reviewer issue left open"]
    document["source_bundle"]["failures"] = [
        {"url": "https://example.test/a", "code": "PROVIDER_FAILED"}
    ]

    limitations = news_presentation(document)["limitations"]

    assert limitations == [
        "Reviewer issue left open",
        "Не удалось извлечь источник: https://example.test/a (PROVIDER_FAILED)",
    ]


def test_review_notes_reference_events_and_sources_by_number():
    document = nasa()
    event = document["events"][0]
    document["critique"]["notes"] = [
        {
            "id": "finding-1",
            "source_ids": [event["source_ids"][1]],
            "event_ids": [event["event_id"], "dart-1"],
            "issue": "Weak quote",
            "action": "Replace quote",
            "resolution": "resolved",
            "resolution_reason": "Merged",
        }
    ]

    note = news_presentation(document)["review"]["notes"][0]

    assert note["source_numbers"] == [2]
    assert note["events"] == [
        {"event_id": "dart-dimorphos-impact", "number": 1},
        {"event_id": "dart-1", "number": None},
    ]


def test_empty_result_has_no_records_and_zero_counts():
    document = nasa()
    document["publications"], document["events"] = [], []

    presentation = news_presentation(document)

    assert presentation["events"] == [] and presentation["sources"] == []
    assert presentation["counts"]["publications"] == 0


def test_brief_scope_is_kept_as_fields():
    presentation = news_presentation(nasa())

    assert presentation["question"].startswith("NASA DART")
    assert presentation["period"] == {"start": None, "end": None}
    assert presentation["domains"] == {"include": ["nasa.gov"], "exclude": []}


def test_input_document_is_not_modified():
    document = nasa()
    original = copy.deepcopy(document)

    news_presentation(document)

    assert document == original
