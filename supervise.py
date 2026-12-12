"""Supervise the approved workers for this competition epoch on an awake Mac."""

import fcntl
import os
import signal
import sqlite3
import subprocess
import sys
import time

from fiberglass import ROOT
from sales import EPOCH, STOP

WORKERS = {
    "recorder": (["fiberglass.py"], ROOT / "STOP_RECORDER"),
    "monitor": (["opportunities.py", "--watch"], ROOT / "STOP_MONITOR"),
    "sales": (["sales.py"], STOP),
}
HALT = ROOT / "STOP_SUPERVISOR"
CRASHES = {signal.SIGABRT, signal.SIGSEGV, signal.SIGBUS, signal.SIGKILL, signal.SIGILL}


def current(db):
    row = db.execute(
        "select epoch from packets where kind='telemetry_pulse' order by rowid desc limit 1"
    ).fetchone()
    return bool(row and row[0] == EPOCH)


def supervise(name, db, run=subprocess.run, sleep=time.sleep):
    args, stop = WORKERS[name]
    failures = 0
    while not HALT.exists() and not stop.exists() and current(db):
        start = time.monotonic()
        print(name, "starting", time.time(), flush=True)
        result = run([sys.executable, "-u", *args], cwd=ROOT)
        print(name, "exit", result.returncode, flush=True)
        if -result.returncode not in CRASHES:
            return
        failures = 1 if time.monotonic() - start > 300 else failures + 1
        sleep(min(60, 2 ** min(6, failures)))


if __name__ == "__main__":
    os.umask(0o077)
    (name,) = sys.argv[1:]
    if name not in WORKERS:
        raise SystemExit("Unknown worker")
    with (ROOT / "data" / f"supervise-{name}.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with sqlite3.connect(f"file:{ROOT}/fiberglass.sqlite3?mode=ro", uri=True) as db:
            supervise(name, db)
