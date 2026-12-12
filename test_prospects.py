from prospects import signals


def test_filter():
    m = {
        "id": "1",
        "sender_id": "peer",
        "topic": "WTB",
        "body": "need ascent software",
        "tick": 25,
    }
    feed = {
        "messages": [
            m,
            m,
            m | {"id": "2", "sender_id": "me"},
            m | {"id": "3", "body": "selling ascent software"},
            m | {"id": "4", "recipient_id": "else"},
        ],
        "tick": 26,
    }
    result = signals(feed, {"listings": []}, "me")
    assert list(result["signals"]) == ["1"]
    assert result["median"] is None


def test_material_request():
    m = {
        "topic": "WTB",
        "sender_id": "them",
        "tick": 1,
        "body": "need refined_rare at leo_freeflyer",
        "id": "a",
    }
    assert (
        signals({"messages": [m], "tick": 1}, {"listings": []}, "me")["signals"]["a"][
            "product"
        ]
        == "refined rare"
    )


def test_private_material_leads_are_epoch_scoped_and_do_not_echo_text(tmp_path):
    from fiberglass import open_store, save
    from prospects import material_replies

    db = open_store(tmp_path / "test.sqlite3")
    for seq, (epoch, sender, recipient, body) in enumerate(
        [
            (8, "peer", "us", "avionics"),
            (9, "us", "peer", "need silicon"),
            (9, "peer", "other", "rare_earths"),
            (9, "peer", "us", "ride at cost"),
            (9, "peer", "us", "refined_rare, zero-g semiconductors. Private terms"),
        ],
        1,
    ):
        save(
            db,
            epoch,
            {
                "seq": seq,
                "tick": seq,
                "kind": "dm_received",
                "data": {
                    "sender_id": sender,
                    "recipient_id": recipient,
                    "topic": "hello",
                    "body": body,
                },
            },
        )
    assert material_replies(db, 9, "us") == [
        {"tick": 5, "seq": 5, "materials": ["refined rare", "zero g semiconductors"]}
    ]
