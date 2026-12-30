"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

from settings import load
Path("/tmp/c.json").write_text(json.dumps({"port": 9000, "name": "file", "extra": 1}))
assert load("/tmp/c.json", {}) == {"port": 9000, "debug": False, "name": "file"}
assert load("/tmp/c.json", {"APP_PORT": "7", "APP_DEBUG": "YES", "APP_EXTRA": "2"}) == {"port": 7, "debug": True, "name": "file"}
assert load("/tmp/c.json", {"APP_DEBUG": "false"})["debug"] is False
assert type(load("/tmp/c.json", {"APP_PORT": "7"})["port"]) is int
