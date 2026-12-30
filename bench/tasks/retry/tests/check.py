"""Checks for this task. Standard library only, so nothing is downloaded."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app")

from retry import retry
def attempt(fails, times, error=KeyError):
    calls, waits = [], []
    @retry(times, (KeyError, OSError), waits.append, delay=0.5)
    def work(x):
        calls.append(x)
        if len(calls) <= fails:
            raise error(len(calls))
        return x * 2
    try:
        result = work(4)
    except Exception as e:
        result = e
    return result, len(calls), waits, work.__name__
assert attempt(2, 4) == (8, 3, [0.5, 1.0], "work")
result, calls, waits, _ = attempt(9, 3)
assert isinstance(result, KeyError) and result.args == (3,) and calls == 3 and waits == [0.5, 1.0]
result, calls, waits, _ = attempt(9, 3, ZeroDivisionError)
assert isinstance(result, ZeroDivisionError) and calls == 1 and waits == []
