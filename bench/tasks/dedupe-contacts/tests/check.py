"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

from dedupe import dedupe
def c(name, email, phone):
    return {"name": name, "email": email, "phone": phone}
assert dedupe([c("Ana", "ANA@x.org", ""), c("", "ana@x.org", "555-01")]) == [c("Ana", "ANA@x.org", "555-01")]
assert dedupe([c("A", "a@x", ""), c("B", "", "1 2"), c("C", "a@x", "12")]) == [c("A", "a@x", "1 2")]
assert dedupe([c("A", "", ""), c("B", "", "")]) == [c("A", "", ""), c("B", "", "")]
assert dedupe([]) == []
