"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

from slugs import slugify
assert slugify("  Crème Brûlée, twice! ", set()) == "creme-brulee-twice"
assert slugify("a" * 29 + " bcd", set()) == "a" * 29
assert slugify("!!!", set()) == "untitled"
assert slugify("Hello World", {"hello-world", "hello-world-2"}) == "hello-world-3"
assert slugify("x" * 40, {"x" * 30}) == "x" * 30 + "-2"
