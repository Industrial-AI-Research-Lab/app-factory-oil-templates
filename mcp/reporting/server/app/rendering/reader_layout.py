NODE_WIDTH = 210
NODE_HEIGHT = 36
ROW_GAP = 12
COLUMN_GAP = 96
HEADER_HEIGHT = 34
COLUMN_LIMIT = 12
LABEL_CHARS = 28


def clipped(text, limit=LABEL_CHARS):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def curve(start, end):
    (x1, y1, c1), (x2, y2, c2) = start, end
    y1, y2 = y1 + NODE_HEIGHT / 2, y2 + NODE_HEIGHT / 2
    if c1 == c2:
        right = x1 + NODE_WIDTH
        bend = right + COLUMN_GAP * 0.45
        return f"M {right} {y1} C {bend} {y1} {bend} {y2} {right} {y2}"
    if c1 < c2:
        sx, ex = x1 + NODE_WIDTH, x2
    else:
        sx, ex = x1, x2 + NODE_WIDTH
    middle = (sx + ex) / 2
    return f"M {sx} {y1} C {middle} {y1} {middle} {y2} {ex} {y2}"


def layered(columns, edges):
    """Show at most COLUMN_LIMIT nodes per column; hidden nodes and their edges are counted."""
    shown = [(title, nodes[:COLUMN_LIMIT]) for title, nodes in columns]
    positions, placed = {}, []
    for index, (_, nodes) in enumerate(shown):
        x = index * (NODE_WIDTH + COLUMN_GAP)
        for row, node in enumerate(nodes):
            y = HEADER_HEIGHT + row * (NODE_HEIGHT + ROW_GAP)
            positions[node["id"]] = (x, y, index)
            placed.append({**node, "x": x, "y": y, "short": clipped(node["label"])})
    drawn = []
    for edge in edges:
        start, end = positions.get(edge["source"]), positions.get(edge["target"])
        if start and end:
            drawn.append({**edge, "path": curve(start, end)})
    rows = max((len(nodes) for _, nodes in shown), default=0)
    count = len(shown)
    return {
        "width": max(count * NODE_WIDTH + (count - 1) * COLUMN_GAP, NODE_WIDTH)
        + COLUMN_GAP // 2,
        "height": HEADER_HEIGHT + max(rows, 1) * (NODE_HEIGHT + ROW_GAP),
        "node_width": NODE_WIDTH,
        "node_height": NODE_HEIGHT,
        "columns": [
            {
                "title": title,
                "x": index * (NODE_WIDTH + COLUMN_GAP),
                "shown": len(nodes),
                "total": len(columns[index][1]),
            }
            for index, (title, nodes) in enumerate(shown)
        ],
        "nodes": placed,
        "edges": drawn,
        "hidden_nodes": sum(
            len(all_) - len(nodes) for (_, all_), (_, nodes) in zip(columns, shown)
        ),
        "hidden_edges": len(edges) - len(drawn),
    }


def bars(entries):
    top = max((count for _, _, count in entries), default=0)
    return [
        {
            "value": value,
            "label": label,
            "count": count,
            "percent": round(100 * count / top) if top else 0,
        }
        for value, label, count in entries
    ]
