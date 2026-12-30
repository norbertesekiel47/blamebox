"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from refunds import export

lines = []
assert (
    export([("r1", "broken", 199900), ("r2", "late;\nangry", 5)], lines.append)
    == 'REFERENCE;REFUND_REASON;AMOUNT\r\nr1;broken;1.999,00 EUR\r\nr2;"late;\nangry";0,05 EUR\r\n'
)
assert lines == ["INFO  | refunds | exported 2 refunds"], lines
