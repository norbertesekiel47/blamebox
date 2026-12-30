#!/bin/bash
set -e
cat > /app/jobs.py <<'PY'
from errors import AppError


def line(level, component, message):
    return f"{level:<5} | {component.lower()} | {message}"


def run(name, job, log):
    try:
        result = job()
    except Exception as error:
        log(line("ERROR", name, f"failed: {error}"))
        raise AppError("JOB-04", f"{name} failed") from error
    log(line("INFO", name, "finished"))
    return result
PY
