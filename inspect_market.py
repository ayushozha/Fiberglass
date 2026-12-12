"""Authenticated, read-only MCP inspection for Fiberglass. Live play uses REST + WS."""

import json
import os

import httpx

from fiberglass import ROOT, TEAM

TOOLS = (
    "get_company_whoami",
    "get_event_info",
    "get_catalog",
    "get_orderbook",
    "get_rfps",
    "get_p2p_market",
    "get_leaderboard",
)
DATA = ROOT / "data"


def inspect(client):
    def rpc(method, params, seq):
        request = {"jsonrpc": "2.0", "method": method, "params": params}
        if seq is not None:
            request["id"] = seq
        resp = client.post("/mcp", json=request).raise_for_status()
        if seq is None:
            return None
        body = resp.json()
        if body.get("id") != seq or "error" in body:
            raise ValueError("MCP error")
        if "mcp-session-id" in resp.headers:
            client.headers["Mcp-Session-Id"] = resp.headers["mcp-session-id"]
        return body["result"]

    hello = rpc(
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "fiberglass", "version": "1"},
        },
        1,
    )
    client.headers["MCP-Protocol-Version"] = hello["protocolVersion"]
    rpc("notifications/initialized", {}, None)
    available = {t["name"] for t in rpc("tools/list", {}, 2)["tools"]}
    if not set(TOOLS) <= available:
        raise ValueError("MCP tools changed")
    state = json.loads((DATA / "tariff.json").read_text())
    snapshots = {}
    for seq, name in enumerate(TOOLS, 3):
        result = rpc("tools/call", {"name": name, "arguments": {}}, seq)
        if result.get("isError"):
            raise ValueError(name)
        d = json.loads(result["content"][0]["text"])
        if name == "get_company_whoami" and (
            d["name"] != TEAM or d["company_id"] != state["company"]
        ):
            raise ValueError("Wrong team")
        snapshots[name] = d
    if (
        max(d["tick"] for d in snapshots.values())
        - min(d["tick"] for d in snapshots.values())
        > 3
    ):
        raise ValueError("Stale MCP snapshots")
    for name, d in snapshots.items():
        (DATA / f"mcp_{name}.json").write_text(json.dumps(d))
    print(
        TEAM,
        hello["serverInfo"],
        len(available),
        "tools",
        len(snapshots),
        "reads",
        snapshots["get_catalog"]["tick"],
    )


if __name__ == "__main__":
    os.umask(0o077)
    with httpx.Client(
        base_url=os.environ["SPACERACE_API_URL"],
        headers={
            "Authorization": "Bearer " + os.environ["SPACERACE_API_TOKEN"],
            "Accept": "application/json, text/event-stream",
            "X-Spacerace-Source": "mcp",
        },
        timeout=10,
    ) as client:
        inspect(client)
