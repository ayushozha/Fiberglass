import httpx
import pytest

from fiberglass import cursor, open_store, record, save


def test_restart_and_duplicate(tmp_path):
    path = tmp_path / "test.sqlite3"
    db = open_store(path)
    p = {"seq": 1, "kind": "telemetry_pulse", "tick": 12}
    save(db, 7, p)
    db.close()
    db = open_store(path)
    save(db, 7, p)
    assert cursor(db, 7) == 1
    assert cursor(db, 8) == 0
    assert db.execute("SELECT count(*) FROM packets").fetchone()[0] == 1


def test_gap():
    db = open_store(":memory:")
    for seq in (1, 4):
        save(db, 2, {"seq": seq, "tick": seq, "kind": "event"})
    assert db.execute("SELECT * FROM gaps").fetchall() == [(2, 2, 3)]


def test_wrong_team():
    def handle(request):
        assert request.url.path == "/v1/company/whoami"
        return httpx.Response(200, json={"name": "Other"})

    with (
        httpx.Client(
            base_url="https://example.org", transport=httpx.MockTransport(handle)
        ) as client,
        pytest.raises(ValueError, match="Unexpected company"),
    ):
        record(client, open_store(":memory:"), True)


def test_epoch_from_hello(monkeypatch):
    from contextlib import nullcontext
    from unittest.mock import Mock

    replies = iter(
        [
            {"name": "Fiberglass", "company_id": "ours"},
            {"company_id": "ours", "min_available_seq": 11, "latest_seq": 11},
            {"ticket": "test"},
        ]
    )
    ws = Mock()
    ws.recv.side_effect = [
        '{"kind":"hello","stream_epoch":8,"company_id":"ours","latest_seq":11}',
        '{"seq":11,"kind":"telemetry_pulse","tick":10}',
    ]
    monkeypatch.setattr("fiberglass.connect", lambda *args, **kw: nullcontext(ws))
    db = open_store(":memory:")
    with httpx.Client(
        base_url="https://example.org",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json=next(replies))
        ),
    ) as client:
        record(client, db, True)
    assert cursor(db, 8) == 11
