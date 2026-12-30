"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

assert json.loads(Path("/app/totals.json").read_text()) == {"north": 5.73, "south": 3.33, "east": 2.5, "west": 1.05}
