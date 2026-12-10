from app.rendering.news_broad_view import STRENGTH, news_broad_view
from app.rendering.news_presentation import news_presentation
from news_support import broad_news_document


def view(**kwargs):
    return news_broad_view(news_presentation(broad_news_document(**kwargs)))


def test_matrix_counts_events_per_category_and_level():
    result = view()
    rows = {row["category"]: row for row in result["matrix"]["rows"]}
    assert result["matrix"]["levels"] == list(STRENGTH)
    total = sum(cell["count"] for row in rows.values() for cell in row["cells"])
    assert total == 30
    assert all(
        cell["level"] in STRENGTH for row in rows.values() for cell in row["cells"]
    )


def test_stage_matrix_has_none_column_for_events_without_adoption():
    result = view()
    assert result["stage_matrix"]["stages"][-1] == "none"
    none_total = sum(
        row["cells"][-1]["count"] for row in result["stage_matrix"]["rows"]
    )
    assert none_total == len([n for n in range(30) if n % 4 == 3])


def test_timeline_buckets_by_month_and_keeps_free_text_dates_separately():
    result = view()
    months = [item["month"] for item in result["timeline"]]
    assert months == sorted(months) and "2026-04" in months
    assert result["undated_events"] == [1]
    assert result["event_months"][1] == "none"
    assert result["event_months"][2] == "2026-05"
    assert result["month_options"][-1]["value"] == "none"


def test_companies_are_ranked_by_total_with_role_split_and_capped():
    result = view(events=60)
    companies = result["companies"]
    assert len(companies) <= 15
    assert [c["total"] for c in companies] == sorted(
        (c["total"] for c in companies), reverse=True
    )
    assert all(
        c["developer"] + c["adopter"] + c["partner"] == c["total"] for c in companies
    )
    assert companies[0]["percent"] == 100
    assert result["company_bars"][0]["value"] == result["companies"][0]["name"]


def test_technology_groups_sorted_by_size_then_strength_inside():
    result = view()
    groups = result["technology_groups"]
    sizes = [len(group["events"]) for group in groups]
    assert sizes == sorted(sizes, reverse=True)
    first = groups[0]["events"]
    strengths = [STRENGTH.index(event["evidence_level"]) for event in first]
    assert strengths == sorted(strengths)
    assert sum(sizes) == 30


def test_domain_groups_collapse_singletons_into_other():
    result = view(publications=7)
    names = [group["domain"] for group in result["domain_groups"]]
    assert names[-1] == "прочие"
    assert sum(len(group["numbers"]) for group in result["domain_groups"]) == 7


def test_all_excluded_document_still_builds_view():
    result = view(publications=10, included=0, events=0)
    assert result["excluded_count"] == 10 - 2
    assert result["technology_groups"] == [] and result["timeline"] == []


def test_sources_are_indexable_by_number_minus_one():
    presentation = news_presentation(broad_news_document())
    for k in (0, 1, 29, 59):
        assert presentation["sources"][k]["number"] == k + 1


def test_domain_groups_label_urlless_sources_as_unavailable():
    document = broad_news_document(publications=4)
    document["publications"][0]["url"] = None
    document["publications"][1]["url"] = None
    result = news_broad_view(news_presentation(document))
    group = next(g for g in result["domain_groups"] if g["domain"] == "none")
    assert group["label"] == "ссылка недоступна"
