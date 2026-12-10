import pytest
from app.rendering.chart_layout import nice_ticks, scatter


def _points(*pairs):
    return [{"x": x, "y": y} for x, y in pairs]


def _inside(chart):
    left, top = chart["plot"]["left"], chart["plot"]["top"]
    right = chart["width"] - chart["plot"]["right"]
    bottom = chart["height"] - chart["plot"]["bottom"]
    return all(
        left <= p["cx"] <= right and top <= p["cy"] <= bottom for p in chart["points"]
    )


def test_ticks_cover_both_ends_when_high_is_off_the_step():
    ticks = nice_ticks(20, 74)
    assert ticks[0] <= 20 and ticks[-1] >= 74
    assert ticks == [20, 40, 60, 80]


def test_ticks_for_equal_ends_span_the_value():
    ticks = nice_ticks(25, 25)
    assert ticks[0] < 25 < ticks[-1]


def test_ticks_for_zero_span_at_zero_are_distinct():
    ticks = nice_ticks(0, 0)
    assert ticks[0] < 0 < ticks[-1]


@pytest.mark.parametrize(
    ("low", "high"),
    [(1e-12, 3e-12), (-7.5, -2.5), (1e17, 1e17 + 16), (0.1, 0.3), (-1e100, 1e100)],
)
def test_ticks_are_distinct_ascending_and_cover_the_range(low, high):
    ticks = nice_ticks(low, high)
    assert ticks[0] <= low and ticks[-1] >= high
    assert all(a < b for a, b in zip(ticks, ticks[1:]))
    assert len(ticks) <= 8


def test_empty_scatter_has_no_ticks():
    chart = scatter([])
    assert chart["points"] == [] and chart["x_ticks"] == [] and chart["y_ticks"] == []


def test_single_point_sits_inside_the_plot():
    chart = scatter(_points((25, 0.8)))
    assert _inside(chart)
    assert chart["x_ticks"][0]["px"] == chart["plot"]["left"]


def test_points_and_edge_ticks_stay_inside_the_plot():
    chart = scatter(_points((20, 3.3), (74, 12.1), (51, 7)))
    right = chart["width"] - chart["plot"]["right"]
    assert _inside(chart)
    assert chart["x_ticks"][0]["px"] == chart["plot"]["left"]
    assert chart["x_ticks"][-1]["px"] == right
    assert chart["y_ticks"][0]["py"] == chart["height"] - chart["plot"]["bottom"]


def test_tick_labels_are_short_decimals():
    chart = scatter(_points((0.1, 1), (0.3, 2)))
    assert [t["label"] for t in chart["x_ticks"]] == [
        "0.1",
        "0.15",
        "0.2",
        "0.25",
        "0.3",
    ]


def test_points_at_extreme_magnitudes_stay_inside_the_plot():
    chart = scatter(_points((-1e100, 1e-100), (1e100, 0), (3, 1e-100)))
    assert _inside(chart)
