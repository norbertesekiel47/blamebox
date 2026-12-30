"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from errors import AppError
from invoice import total

assert total([("2.5", 101)]) == "2,53 EUR"
assert total([("0.5", 101), ("0.5", 101)]) == "1,02 EUR"
assert total([("0.5", 5), ("0.5", 9)]) == "0,08 EUR"
assert total([("1", 123456789)]) == "1.234.567,89 EUR"
assert total([]) == "0,00 EUR"
try:
    total([("-1", 100)])
except AppError as error:
    assert error.code == "INV-02", error.code
else:
    raise AssertionError("no AppError")
