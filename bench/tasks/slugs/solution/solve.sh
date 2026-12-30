#!/bin/bash
set -e
cat > /app/slugs.py <<'PY'
import re
import unicodedata


def slugify(title, taken):
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:30].rstrip("-") or "untitled"
    unique, number = slug, 2
    while unique in taken:
        unique, number = f"{slug}-{number}", number + 1
    return unique
PY
