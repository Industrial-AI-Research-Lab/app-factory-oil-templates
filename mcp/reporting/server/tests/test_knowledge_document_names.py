import pytest
from app.errors import ReportError
from app.rendering.knowledge_reader_view import knowledge_view
from app.rendering.source_reports import build_source_report
from news_support import news_document
from reader_support import COLLECTION, ENVELOPE, knowledge_sources

NAMES = [{"source_id": "source-a", "filename": "sample-a.txt"}]


def artifacts():
    return [
        {"role": role, "sha256": f"{index:064x}", "document": document}
        for index, (role, document) in enumerate(knowledge_sources())
    ]


def build(version="1.3.0", **envelope):
    return build_source_report(
        {**ENVELOPE, **envelope}, "knowledge", artifacts(), COLLECTION, version
    )


def document_titles(report):
    return sorted(source["title"].split(" / ")[0] for source in report["sources"])


def test_presentation_refs_carry_the_document_filename():
    refs = build(sources=NAMES)["presentation"]["refs"]

    assert {ref["source_id"]: ref.get("filename") for ref in refs} == {
        "source-a": "sample-a.txt",
        "source-b": None,
    }


@pytest.mark.parametrize("envelope", [{}, {"sources": None}, {"sources": []}])
def test_absent_filenames_leave_refs_unchanged(envelope):
    refs = build(**envelope)["presentation"]["refs"]

    assert all(set(ref) == {"number", "source_id", "fragment_id"} for ref in refs)


def test_source_titles_name_the_document_file():
    assert document_titles(build(sources=NAMES)) == ["sample-a.txt", "source-b"]


def test_documents_sharing_a_filename_are_told_apart_by_short_id():
    names = [
        {"source_id": "source-a", "filename": "sample.txt"},
        {"source_id": "source-b", "filename": "sample.txt"},
    ]

    view = knowledge_view(build(sources=names)["presentation"])

    assert [option["label"] for option in view["documents"]] == [
        "sample.txt · source-a",
        "sample.txt · source-b",
    ]


def test_filenames_at_their_limits_are_accepted():
    names = [
        {"source_id": "source-a", "filename": "a" * 255},
        {"source_id": "s" * 256, "filename": "b.txt"},
    ] + [{"source_id": f"extra-{index}", "filename": "c.txt"} for index in range(998)]

    refs = build(sources=names)["presentation"]["refs"]

    assert refs[0]["filename"] == "a" * 255


@pytest.mark.parametrize(
    "sources",
    [
        {},
        "sample-a.txt",
        [None],
        [{"source_id": "source-a"}],
        [{"filename": "sample-a.txt"}],
        [{"source_id": 1, "filename": "sample-a.txt"}],
        [{"source_id": "source-a", "filename": None}],
        [{"source_id": "", "filename": "sample-a.txt"}],
        [{"source_id": "source-a", "filename": " "}],
        [{"source_id": "s" * 257, "filename": "sample-a.txt"}],
        [{"source_id": "source-a", "filename": "a" * 256}],
        NAMES * 2,
        [{"source_id": f"s-{index}", "filename": "a.txt"} for index in range(1001)],
    ],
    ids=[
        "object",
        "string",
        "null-entry",
        "no-filename",
        "no-source-id",
        "numeric-source-id",
        "null-filename",
        "empty-source-id",
        "blank-filename",
        "long-source-id",
        "long-filename",
        "duplicate-source-id",
        "too-many",
    ],
)
def test_malformed_filenames_are_rejected(sources):
    with pytest.raises(ReportError) as error:
        build(sources=sources)

    assert (error.value.code, error.value.details) == (
        "INVALID_INPUT",
        {"field": "sources"},
    )


def test_earlier_knowledge_versions_ignore_the_sources_field():
    legacy = [{"id": "s1", "title": "Legacy source", "url": None}]

    assert document_titles(build("1.2.0", sources=legacy)) == ["source-a", "source-b"]


def test_news_reader_ignores_the_sources_field():
    document = news_document()

    report = build_source_report(
        {**ENVELOPE, "sources": {}},
        "news",
        [{"role": None, "sha256": "a" * 64, "document": document}],
        None,
        "1.2.0",
    )

    assert [source["id"] for source in report["sources"]] == [
        item["source_id"] for item in document["publications"]
    ]
