import argparse

METRES = {"km": 1000.0, "m": 1.0, "mi": 1609.344, "ft": 0.3048}

parser = argparse.ArgumentParser()
parser.add_argument("value", type=float)
parser.add_argument("--from", dest="source", required=True)
args = parser.parse_args()
print(args.value * METRES[args.source])
