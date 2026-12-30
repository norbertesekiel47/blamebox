"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

assert Path("/app/report.txt").read_text().split("\n") == ["2026-05-01 09:00 2", "2026-05-01 11:00 1", "2026-05-02 09:00 1", ""]
