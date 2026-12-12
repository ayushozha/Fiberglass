import signal
import sqlite3
from types import SimpleNamespace

import pytest

import supervise as s


@pytest.mark.parametrize(
    "code,expected",
    [(-signal.SIGKILL, 2), (-signal.SIGABRT, 2), (-signal.SIGTERM, 1), (0, 1), (1, 1)],
)
def test_restart_only_crashes(tmp_path, monkeypatch, code, expected):
    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,kind)")
    db.execute("insert into packets values(?, 'telemetry_pulse')", (s.EPOCH,))
    stop = tmp_path / "STOP_SALES"
    monkeypatch.setitem(s.WORKERS, "sales", (["sales.py"], stop))
    monkeypatch.setattr(s, "HALT", tmp_path / "halt")
    calls = []

    def run(args, cwd):
        calls.append(args)
        return SimpleNamespace(returncode=code if len(calls) == 1 else 0)

    s.supervise("sales", db, run, lambda _: None)
    assert len(calls) == expected
    stop.touch()
    s.supervise("sales", db, run)
    stop.unlink()
    db.execute("insert into packets values(?, 'telemetry_pulse')", (s.EPOCH + 1,))
    s.supervise("sales", db, run)
    assert len(calls) == expected


def test_real_child_crash_once(tmp_path, monkeypatch):
    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,kind)")
    db.execute("insert into packets values(?, 'telemetry_pulse')", (s.EPOCH,))
    marker = tmp_path / "attempts"
    script = tmp_path / "worker.py"
    script.write_text("""
import os, signal, sys
with open(sys.argv[1], 'a') as f:
    f.write('x')
    first = f.tell() == 1
if first:
    os.kill(os.getpid(), signal.SIGKILL)
""")
    monkeypatch.setitem(
        s.WORKERS, "probe", ([str(script), str(marker)], tmp_path / "stop")
    )
    monkeypatch.setattr(s, "HALT", tmp_path / "halt")
    delays = []
    s.supervise("probe", db, sleep=delays.append)
    assert marker.read_text() == "xx"
    assert delays == [2]
