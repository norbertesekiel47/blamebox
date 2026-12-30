#!/bin/bash
set -e
cat > /app/convert.py <<'PY'
import argparse

METRES = {"km": 1000.0, "m": 1.0, "mi": 1609.344, "ft": 0.3048}

parser = argparse.ArgumentParser()
parser.add_argument("value", type=float)
parser.add_argument("--from", dest="source", required=True, choices=METRES)
parser.add_argument("--to", dest="target", required=True, choices=METRES)
args = parser.parse_args()
print(f"{args.value * METRES[args.source] / METRES[args.target]:.2f}")
PY
