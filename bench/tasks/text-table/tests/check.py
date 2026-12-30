"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

from table import render
assert render(["name", "n"], [["apple", 3], ["fig", 120]]) == "name     n\n-----  ---\napple    3\nfig    120"
assert render(["a", "note"], [[1.5, "x"], ["two", ""]]) == "a    note\n---  ----\n1.5  x\ntwo"
assert render(["a", "b"], []) == "a  b\n-  -"
