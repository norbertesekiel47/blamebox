#!/bin/bash
set -e
cat > /app/table.py <<'PY'
def render(headers, rows):
    columns = [[row[i] for row in rows] for i in range(len(headers))]
    widths = [max(len(str(c)) for c in [h, *col]) for h, col in zip(headers, columns)]

    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    def cell(value, width, right):
        return str(value).rjust(width) if right else str(value).ljust(width)

    numeric = [bool(col) and all(number(c) for c in col) for col in columns]
    lines = [
        "  ".join(cell(h, w, n) for h, w, n in zip(headers, widths, numeric)),
        "  ".join("-" * w for w in widths),
    ]
    lines += ["  ".join(cell(c, w, number(c)) for c, w in zip(row, widths)) for row in rows]
    return "\n".join(line.rstrip() for line in lines)
PY
