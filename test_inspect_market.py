import json

import httpx
import pytest

import inspect_market as m


@pytest.mark.parametrize("company", ["us", "other"])
def test_mcp(tmp_path, monkeypatch, company):
    monkeypatch.setattr(m, "DATA", tmp_path)
    (tmp_path / "tariff.json").write_text('{"company":"us"}')
    calls = []

    def api(req):
        assert req.url.path == "/mcp"
        rpc = json.loads(req.content)
        method = rpc["method"]
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "initialize":
            r = {"protocolVersion": "2025-06-18", "serverInfo": {}}
        elif method == "tools/list":
            r = {"tools": [{"name": n} for n in m.TOOLS]}
        else:
            assert method == "tools/call"
            name = rpc["params"]["name"]
            assert name.startswith("get_") and "telemetry" not in name
            calls.append(name)
            r = {
                "content": [
                    {
                        "text": json.dumps(
                            {"name": "Fiberglass", "company_id": company, "tick": 18}
                        )
                    }
                ]
            }
        return httpx.Response(200, json={"id": rpc["id"], "result": r})

    with httpx.Client(
        base_url="https://example.org", transport=httpx.MockTransport(api)
    ) as client:
        if company == "other":
            with pytest.raises(ValueError, match="Wrong team"):
                m.inspect(client)
            assert len(calls) == 1
        else:
            m.inspect(client)
            assert len(list(tmp_path.glob("mcp_*.json"))) == 7
