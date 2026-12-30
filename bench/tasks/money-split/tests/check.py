"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

from bill import split
assert split(1000, 3) == [334, 333, 333]
assert split(2, 3) == [1, 1, 0]
assert split(-1000, 3) == [-334, -333, -333]
assert split(0, 2) == [0, 0]
assert sum(split(10**17 + 1, 7)) == 10**17 + 1
try:
    split(5, 0)
except ValueError:
    pass
else:
    raise AssertionError("no ValueError")
