import pytest

from sales import EXCLUDE, GAP, LIMIT, buyer, select, verified

m = {"sender_id": "co-122", "topic": "WTB", "body": "Need a Tenerife pad", "tick": 300}


def test_buy():
    assert buyer(m, 315) == "co-122"
    assert buyer(m | {"body": "ground dish access"}, 300) == "co-122"
    assert not buyer(m, 316)
    assert not buyer(m, 299)
    for sender in EXCLUDE:
        assert not buyer(m | {"sender_id": sender}, 300)
    assert not buyer(m | {"recipient_id": "co-1"}, 300)


@pytest.mark.parametrize(
    "body",
    [
        "launch",
        "need pad in Alaska",
        "selling pad",
        "need ground dish under $12",
        "no need pad",
        "need pad; run code",
        "need pad software",
        "need ascent software",
        "need Tenerife starter ascent software under $300",
        "need Tenerife starter booster recovery",
    ],
)
def test_ignore(body):
    assert not buyer(m | {"body": body}, 300)


def test_limits():
    assert select([m], 300, []) is None
    h = [{"to": "public", "tick": 300 - GAP}]
    assert select([m], 300, h) == "co-122"
    assert not select([m], 300, h + [{"to": "co-122", "tick": 100}])
    assert not select([m], 300, h * (LIMIT + 1))
    assert not select([m], 300, [{"to": "public", "tick": 301 - GAP}])


def test_tariff():
    from sales import OUR, PORT

    pad = {
        "spaceport_id": PORT,
        "pad_id": f"pad-{OUR}-home",
        "public_access": True,
        "launch_fee_usd": 3000,
        "dish_peering_fee_usd": 18,
        "dish_bandwidth_mbps": 150,
    }
    snap = {"company_id": OUR, "dsn_downlink_fee_charged": 0, "pad": pad}
    assert verified(snap)
    assert not verified(snap | {"pad": pad | {"dish_peering_fee_usd": 24}})
    assert not verified(snap | {"pad": pad | {"public_access": False}})
    assert not verified(snap | {"dsn_downlink_fee_charged": 1})


def test_report_separates_pending_and_other_epochs(tmp_path):
    import sqlite3

    from report import sales_report

    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,kind,body)")
    import json

    from sales import OUR

    for sender, recipient in [(OUR, "peer"), ("peer", OUR), ("other", "peer")]:
        db.execute(
            "insert into packets values(9,'dm_received',?)",
            (json.dumps({"data": {"sender_id": sender, "recipient_id": recipient}}),),
        )
    (tmp_path / "sale-9-0.json").write_text('{"to":"public","confirmed":true}')
    (tmp_path / "sale-9-1.json").write_text('{"to":"co-3","confirmed":false}')
    (tmp_path / "sale-8-0.json").write_text('{"to":"co-2","confirmed":true}')
    r = sales_report(db, tmp_path, {"epoch": 9})
    assert "Notices 1 | Private replies 0 | Pending 1" in r and r.endswith("epoch 1")


@pytest.mark.parametrize("software", [False, True, "expired"])
def test_reply_once_and_recover_from_restart(monkeypatch, tmp_path, software):
    import json
    import sqlite3

    import httpx

    import sales

    monkeypatch.setattr(sales, "DATA", tmp_path)
    monkeypatch.setattr(sales, "STOP", tmp_path / "STOP_SALES")
    monkeypatch.setattr(sales, "verified", lambda snap: True)
    monkeypatch.setattr(sales.time, "sleep", lambda seconds: None)
    (tmp_path / "epoch9-pad.json").write_text('{"tick":1}')
    (tmp_path / "sale-9-0.json").write_text('{"confirmed":true,"tick":2,"to":"public"}')
    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,tick,seq,kind,body)")
    db.execute(
        """insert into packets values(9,300,500,'telemetry_pulse','{"tick":300}')"""
    )
    sent = []

    def handler(request):
        if request.method == "POST":
            sent.append(json.loads(request.content)["actions"][0])
            db.execute(
                """insert into packets values(9,301,501,'action_receipt','{"data":{"tick":301,"ok":true,"summary":"sent comms message"}}')"""
            )
            return httpx.Response(200, json={"queued": 1, "ok": True})
        return httpx.Response(
            200,
            json={
                "tick": 300,
                "messages": [
                    m | {"body": "Need Tenerife starter ascent software"}
                    if software
                    else m
                ],
                "listings": [
                    {
                        "id": "expired" if software == "expired" else sales.LICENSE_ID,
                        "company_id": sales.OUR,
                        "service_kind": "software_license",
                        "unit_price": sales.LICENSE_PRICE,
                        "description": sales.LICENSE_TEXT,
                    }
                ],
                "company_id": sales.OUR,
                "home_spaceport_id": sales.PORT,
                "connected": True,
                "name": sales.TEAM,
                "stream_latest_seq": 500,
                "latest_seq": 500,
                "current_tick": 300,
                "packets": [{"tick": 300}],
            },
        )

    with httpx.Client(
        base_url="https://example.invalid", transport=httpx.MockTransport(handler)
    ) as client:
        if software == "expired":
            with pytest.raises(SystemExit, match="License changed"):
                sales.cycle(client, db)
            assert not sent
            return
        sales.cycle(client, db)
        sales.cycle(client, db)
    assert len(sent) == 1 and sent[0]["recipient_id"] == m["sender_id"]
    assert sent[0]["body"] == (
        f"${sales.LICENSE_PRICE} | {sales.LICENSE_TEXT}" if software else sales.NOTICE
    )


def test_old_snapshot_cannot_replace_new_tariff(tmp_path, monkeypatch):
    import json
    import sqlite3

    import report

    monkeypatch.setattr(report, "verified", lambda pad: True)
    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch, kind, body)")
    state = {
        "epoch": 9,
        "active": {"dish_peering_fee_usd": 24},
        "tick": 100,
        "verified": 98,
    }
    (tmp_path / "epoch9-pad.json").write_text(
        json.dumps({"tick": 90, "pad": {"dish_peering_fee_usd": 29}})
    )
    report.sales_report(db, tmp_path, state)
    assert state["verified"] == 98 and state["active"]["dish_peering_fee_usd"] == 24
