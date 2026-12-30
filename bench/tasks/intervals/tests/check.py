"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

from intervals import gaps, merge
data = [[5, 8], [1, 3], [3, 4], [6, 7], [10, 12]]
assert merge(data) == [(1, 4), (5, 8), (10, 12)]
assert data == [[5, 8], [1, 3], [3, 4], [6, 7], [10, 12]]
assert gaps(data) == [(4, 5), (8, 10)]
assert merge([]) == [] and gaps([]) == [] and gaps([(1, 2)]) == []
