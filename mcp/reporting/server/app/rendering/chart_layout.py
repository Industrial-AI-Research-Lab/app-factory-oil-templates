import math

WIDTH, HEIGHT = 640, 260
PLOT = {"left": 56, "top": 16, "right": 16, "bottom": 40}
NICE_STEPS = (1, 2, 5, 10)
# Below this relative span doubles cannot hold distinct tick values, so the
# axis is widened around the values instead of dividing a zero-width range.
MIN_RELATIVE_SPAN = 1e-9


def _widened(low, high):
    scale = max(abs(low), abs(high))
    if high - low > scale * MIN_RELATIVE_SPAN:
        return low, high
    pad = scale / 2 or 1
    return low - pad, high + pad


def nice_ticks(low, high, count=5):
    low, high = _widened(low, high)
    exponent = math.floor(math.log10((high - low) / count))
    magnitude = 10.0**exponent
    step = next(
        s * magnitude for s in NICE_STEPS if s * magnitude >= (high - low) / count
    )
    first = math.floor(low / step)
    last = math.ceil(high / step)
    return [round((first + i) * step, -exponent) for i in range(last - first + 1)]


def _label(value):
    return f"{value:.12g}"


def scatter(points, width=WIDTH, height=HEIGHT, plot=PLOT):
    if not points:
        return {
            "points": [],
            "x_ticks": [],
            "y_ticks": [],
            "width": width,
            "height": height,
            "plot": plot,
        }
    xs, ys = [p["x"] for p in points], [p["y"] for p in points]
    x_ticks, y_ticks = nice_ticks(min(xs), max(xs)), nice_ticks(min(ys), max(ys))
    x0, x1 = min(x_ticks[0], min(xs)), max(x_ticks[-1], max(xs))
    y0, y1 = min(y_ticks[0], min(ys)), max(y_ticks[-1], max(ys))
    inner_w = width - plot["left"] - plot["right"]
    inner_h = height - plot["top"] - plot["bottom"]

    def px(x):
        return round(plot["left"] + (x - x0) / (x1 - x0) * inner_w, 1)

    def py(y):
        return round(plot["top"] + (1 - (y - y0) / (y1 - y0)) * inner_h, 1)

    return {
        "points": [{**p, "cx": px(p["x"]), "cy": py(p["y"])} for p in points],
        "x_ticks": [{"x": t, "label": _label(t), "px": px(t)} for t in x_ticks],
        "y_ticks": [{"y": t, "label": _label(t), "py": py(t)} for t in y_ticks],
        "width": width,
        "height": height,
        "plot": plot,
    }
