"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from errors import AppError
from jobs import run

lines = []
assert run("Nightly", lambda: 7, lines.append) == 7


def broken():
    raise RuntimeError("disk full")


try:
    run("Import", broken, lines.append)
except AppError as error:
    assert error.code == "JOB-04", error.code
else:
    raise AssertionError("no AppError")
assert lines == ["INFO  | nightly | finished", "ERROR | import | failed: disk full"], lines
