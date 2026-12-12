"""Read-only signals, no message delivery and no raw chat archive."""

import re
from statistics import median

WANT = re.compile(
    r"\b(wtb|buying|seeking|need(?:ed)?|looking for|want to buy|will pay|requesting)\b",
    re.IGNORECASE,
)
PRODUCT = re.compile(
    r"\b(software|ascent|gnc|launch|pad|dish|peering|license|rideshare|compute|power|refined rare|rare earths|zero g semiconductors|semiconductors|silicon|shipyard|refining|avionics|structural parts|relay|water ice)\b",
    re.IGNORECASE,
)
OFFER = re.compile(
    r"\b(selling|offering|for sale|we sell|we offer|listing|available now)\b",
    re.IGNORECASE,
)


def signals(feed, listings, cid):
    leads = {}
    for m in feed["messages"]:
        body = (m["topic"] + " " + m["body"]).replace("_", " ")
        match = PRODUCT.search(body)
        if (
            m["sender_id"] == cid
            or m.get("recipient_id")
            or not match
            or not WANT.search(body)
            or OFFER.search(body)
        ):
            continue
        leads[m["id"]] = {
            "tick": m["tick"],
            "sender": m["sender_id"],
            "product": match[0].lower(),
        }
    software = [
        x for x in listings["listings"] if x["service_kind"] == "software_license"
    ]
    prices = [x["unit_price"] for x in software]
    return {
        "tick": feed["tick"],
        "signals": leads,
        "ads": len(prices),
        "sellers": len({x["company_id"] for x in software}),
        "median": median(prices) if prices else None,
        "our_listings": sum(x["company_id"] == cid for x in software),
    }


def funnel(db, epoch, tick):
    rows = db.execute(
        "SELECT body FROM checks WHERE epoch=? AND tick BETWEEN ? AND ? ORDER BY tick",
        (epoch, tick - 30, tick),
    )
    leads = {}
    for (body,) in rows:
        import json

        d = json.loads(body)
        leads.update(d.get("sales", {}).get("signals", {}))
    return [r for r in leads.values() if tick - 30 < r["tick"] <= tick]


MATERIAL = re.compile(
    r"\b(?:rare earths?|refined rare|rare metals?|(?:zero g |zero gravity )?semiconductors?|chips?|silicon|regolith|avionics|structural parts)\b"
)


def material_replies(db, epoch, owner):
    """Review candidates only. A mention is neither a price nor proof of supply."""
    rows = db.execute(
        """SELECT tick,seq,json_extract(body,'$.data.topic'),json_extract(body,'$.data.body')
           FROM packets WHERE epoch=? AND kind='dm_received'
           AND json_extract(body,'$.data.recipient_id')=?
           AND json_extract(body,'$.data.sender_id')<>? ORDER BY seq DESC""",
        (epoch, owner, owner),
    )
    replies = []
    for tick, seq, topic, body in rows:
        words = re.sub(r"[_-]+", " ", f"{topic} {body}".casefold())
        products = sorted(set(MATERIAL.findall(words)))
        if products:
            replies.append({"tick": tick, "seq": seq, "materials": products})
    return replies
