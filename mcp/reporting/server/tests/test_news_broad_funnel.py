from app.rendering.news_coverage import FUNNEL_STAGES, funnel
from broad_cards_support import cards_document


def discovery(**changes):
    value = cards_document()["discovery"]
    value.update(changes)
    return value


def rows(value):
    return {row["label"]: row["counts"] for row in funnel(value)["rows"]}


def test_stages_run_from_search_results_to_events():
    assert FUNNEL_STAGES == (
        "Выдача",
        "В окне",
        "Уникальные",
        "Кап",
        "Отобрано screener",
        "Сохранено",
        "Включено",
        "События",
    )


def test_each_round_fills_only_its_discovery_stages():
    result = rows(discovery())
    assert result["Раунд 1"] == [300, 210, 140, 120, None, None, None, None]
    assert result["Раунд 2"] == [60, 50, 30, 25, None, None, None, None]


def test_totals_sum_the_rounds_and_add_document_counts():
    assert rows(discovery())["Итого"] == [360, 260, 170, 145, 110, 60, 45, 30]


def test_rows_are_ordered_rounds_first_then_totals():
    labels = [row["label"] for row in funnel(discovery())["rows"]]
    assert labels == ["Раунд 1", "Раунд 2", "Итого"]


def test_single_round_totals_equal_that_round():
    value = discovery()
    value["rounds"] = value["rounds"][:1]
    result = rows(value)
    assert list(result) == ["Раунд 1", "Итого"]
    assert result["Итого"][:4] == result["Раунд 1"][:4]


def test_missing_rounds_leave_only_totals_from_document_counts():
    value = discovery()
    value.pop("rounds")
    result = rows(value)
    assert list(result) == ["Итого"]
    assert result["Итого"] == [240, 140, 96, 145, 110, 60, 45, 30]


def test_empty_rounds_behave_like_missing_rounds():
    assert list(rows(discovery(rounds=[]))) == ["Итого"]


def test_null_screening_counts_leave_the_stage_empty():
    value = discovery(screened_selected=None, screened_rejected=None)
    assert rows(value)["Итого"][4] is None
    assert funnel(value)["screened_rejected"] is None


def test_absent_window_and_cap_counts_leave_their_stages_empty():
    value = discovery()
    for key in ("rounds", "returned", "dropped_out_of_window"):
        value.pop(key)
    assert rows(value)["Итого"][:4] == [240, None, 96, None]


def test_round_with_non_numeric_count_shows_an_empty_cell():
    value = discovery()
    value["rounds"][0]["raw_rows"] = None
    assert rows(value)["Раунд 1"][:2] == [None, None]
