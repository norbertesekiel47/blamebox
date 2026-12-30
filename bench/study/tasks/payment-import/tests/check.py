"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from errors import AppError
from payments import read

lines = []
assert read([("a", "12.345"), ("b", "0.125"), ("c", "2000")], lines.append) == {
    "a": 1235,
    "b": 13,
    "c": 200000,
}
assert lines == ["INFO  | payments | total 2.012,48 EUR"], lines
try:
    read([("a", "1"), ("a", "2")], lines.append)
except AppError as error:
    assert error.code == "PAY-03", error.code
else:
    raise AssertionError("no AppError")
