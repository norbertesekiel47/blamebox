"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from datetime import date

from audit import entry

assert (
    entry(date(2026, 7, 4), "kim", "deleted order 7")
    == "WARN  | audit | 04.07.2026 kim deleted order 7"
)
