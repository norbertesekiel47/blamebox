"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

from pages import page
data = list(range(1, 11))
assert page(data, 1, 4) == {"items": [1, 2, 3, 4], "page": 1, "pages": 3, "has_next": True, "has_previous": False}
assert page(data, 3, 4)["items"] == [9, 10] and page(data, 3, 4)["has_next"] is False
assert page(data, 99, 4)["page"] == 3 and page(data, 0, 4)["page"] == 1
assert page(data, 2, 5)["pages"] == 2
assert page([], 1, 4) == {"items": [], "page": 1, "pages": 1, "has_next": False, "has_previous": False}
