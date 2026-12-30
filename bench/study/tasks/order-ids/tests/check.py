"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from ids import next_id

lines = []
assert next_id(["ord-000009-9", "ord-000108-9", "ord-000042-6"], lines.append) == "ord-000109-0"
assert next_id([], lines.append) == "ord-000001-1"
assert lines == [
    "INFO  | orders | created ord-000109-0",
    "INFO  | orders | created ord-000001-1",
], lines
