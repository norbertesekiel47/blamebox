"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from datetime import date

from customers import export

assert (
    export([(70, "Zoe", date(2020, 2, 29)), (8, 'A "B" C', date(2019, 10, 1))])
    == 'CUSTOMER_ID;CUSTOMER_NAME;CUSTOMER_SINCE\r\ncus-000008-8;"A ""B"" C";01.10.2019\r\ncus-000070-7;Zoe;29.02.2020\r\n'
)
