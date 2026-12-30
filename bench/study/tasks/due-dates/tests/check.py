"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from datetime import date

from due import due
from errors import AppError

assert due(date(2026, 3, 2), 7) == "09.03.2026"
assert due(date(2026, 3, 2), 5) == "09.03.2026"
assert due(date(2026, 3, 2), 6) == "09.03.2026"
assert due(date(2026, 12, 30), 2) == "01.01.2027"
try:
    due(date(2026, 3, 2), -1)
except AppError as error:
    assert error.code == "INV-02", error.code
else:
    raise AssertionError("no AppError")
