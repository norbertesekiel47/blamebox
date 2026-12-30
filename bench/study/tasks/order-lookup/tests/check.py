"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from errors import AppError
from orders import find

orders = {"ord-000042-6": {"n": 1}, "ord-123456-1": {"n": 2}}
assert find(orders, 42) == {"n": 1}
assert find(orders, 123456) == {"n": 2}
try:
    find(orders, 43)
except AppError as error:
    assert error.code == "ORD-01", error.code
else:
    raise AssertionError("no AppError")
