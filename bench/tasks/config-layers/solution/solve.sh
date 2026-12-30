#!/bin/bash
set -e
cat > /app/settings.py <<'PY'
import json

DEFAULTS = {"port": 8000, "debug": False, "name": "app"}


def _convert(text, default):
    if isinstance(default, bool):
        return text.lower() in ("1", "true", "yes")
    return type(default)(text)


def load(path, env):
    result = dict(DEFAULTS)
    with open(path) as f:
        result.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    for name, default in DEFAULTS.items():
        key = f"APP_{name.upper()}"
        if key in env:
            result[name] = _convert(env[key], default)
    return result
PY
