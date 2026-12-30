#!/bin/bash
set -e
cat > /app/pages.py <<'PY'
def page(items, number, size):
    pages = max(1, -(-len(items) // size))
    number = min(max(number, 1), pages)
    start = (number - 1) * size
    return {
        "items": items[start : start + size],
        "page": number,
        "pages": pages,
        "has_next": number < pages,
        "has_previous": number > 1,
    }
PY
