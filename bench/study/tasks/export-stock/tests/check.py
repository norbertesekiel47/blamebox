"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from stock import export

assert (
    export([(42, "Lamp", 3), (999999, "Chair; oak", 0)])
    == 'ITEM_ID;ITEM_NAME;COUNT\r\nsku-000042-6;Lamp;3\r\nsku-999999-4;"Chair; oak";0\r\n'
)
