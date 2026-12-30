"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

def run(*args):
    return subprocess.run([sys.executable, "/app/convert.py", *args], capture_output=True, text=True)

assert run("5", "--from", "km", "--to", "mi").stdout.strip() == "3.11"
assert run("10", "--from", "ft", "--to", "m").stdout.strip() == "3.05"
assert run("1", "--from", "m", "--to", "m").stdout.strip() == "1.00"
bad = run("1", "--from", "m", "--to", "parsec")
assert bad.returncode == 2 and bad.stdout == ""
