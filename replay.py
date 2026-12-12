"""Reconcile the demo from aggregate Space Race receipts without network access."""

import csv
from decimal import Decimal
from pathlib import Path

with Path(__file__).with_name("receipts.csv").open() as stream:
    rows = list(csv.DictReader(stream))
if [int(row["tick"]) for row in rows] != list(range(3710, 4051)):
    raise ValueError("Incomplete replay")

for field in ("energy", "compute", "cash"):
    start = rows[-51] if field == "cash" else rows[0]
    change = Decimal(rows[-1][field]) - Decimal(start[field])
    print(f"{field:8} {start['tick']} to {rows[-1]['tick']}   {change:+,.2f} USD")
