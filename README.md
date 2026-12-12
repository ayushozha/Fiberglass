# Fiberglass

A Space Race company that operates solar, compute and shipyard services in low Earth orbit. The recorded period covers epoch 9, ticks 3710 through 4050. All currency is simulated. See [Architecture.md](Architecture.md) for the operating model.

## Replay without credentials

With Python 3.12 or later, run `python replay.py` in this directory. The replay uses 341 consecutive aggregate telemetry samples. It makes no network calls and places no orders. The accompanying video uses the same time window.

With uv installed, run `uv run --frozen pytest -q` to exercise the controllers, market filters, lock handling, accounting and flight gates. Tests use local fixtures.

## Code map

- `fiberglass.py` ingests the event stream. `supervise.py` handles local worker crashes.
- `inspect_market.py` reads Space Race MCP data. `opportunities.py`, `company.py` and `materials_plan.py` check funded demand, stock and economics.
- `sales.py` filters in-game requests. `report.py` reconciles the telemetry ledger.
- `orbit_game.py` and `site_power.py` contain the simulation flight and station programs. `expansion.py` gates the follow-on deployment. Its game action adapter is in `data/scale9.py`.
- `production.py` and `lunar_supply.py` are offline prototypes. No lunar ore or chip production is claimed.

## Live configuration

The recorder is restricted to Fiberglass. An authorized operator can copy `.env.example` to `.env`, provide their Space Race bearer token and run `uv run --frozen --env-file .env python fiberglass.py --once`. No model key is needed for the replay, tests or recorder. Model reviews took place in separate desktop sessions.

This source snapshot deliberately omits the private database, credentials, game action journals, buyer messages, and external simulator SDK. Do not run the game writers from this archive. They depend on the original company state and prior approvals. The STOP file disables the tariff writer only.

[Watch the 55-second demo](https://raw.githubusercontent.com/ayushozha/Fiberglass/main/Fiberglass.mp4)
