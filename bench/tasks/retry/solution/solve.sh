#!/bin/bash
set -e
cat > /app/retry.py <<'PY'
import functools


def retry(times, on, sleep, delay=1.0):
    def decorate(function):
        @functools.wraps(function)
        def wrapper(*args, **kwargs):
            wait = delay
            for attempt in range(1, times + 1):
                try:
                    return function(*args, **kwargs)
                except on:
                    if attempt == times:
                        raise
                    sleep(wait)
                    wait *= 2

        return wrapper

    return decorate
PY
