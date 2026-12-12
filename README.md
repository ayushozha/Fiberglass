# Fiberglass

A Space Race company that operates solar, compute and shipyard services in low Earth orbit. The [video data](market.csv) covers epoch 12, ticks 5354 through 6061. All currency is simulated. See [Architecture.md](Architecture.md) for the operating model.

## Replay without credentials

With Python 3.12 or later, run `python replay.py` in this directory. The replay uses 341 consecutive aggregate telemetry samples. It makes no network calls and places no orders. This earlier window covers ticks 3710 through 4050.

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

## Film sources

[Watch the competition cut](Fiberglass.mp4) · [Flight telemetry](flight.csv) · [Market checkpoints](market.csv)

The map footage comes from [Space Race](https://space-race.durableintel.com/#/live). The flight path uses Commerce Lift 6 samples from tick 5672. The final sample is at 570 seconds and the game confirmed orbit at 571 seconds. The map was captured later. The two station losses are recorded at ticks 3801 and 3818.

Illustrative flight footage courtesy of NASA. The archive clips show real missions and are labeled separately from the game. NASA does not endorse this project.


- [Artemis I Isolated Launch Views](https://images.nasa.gov/details/KSC-20221116-MH-AJN01-0001-Artemis_I_Isolated_Launch_Views-3314595)
- [Artemis I Launch Rollout - Aerials](https://images.nasa.gov/details/KSC-20220816-MH-RLB01-0001-Artemis_I_Launch_Rollout_AERIALS-3312013)
- [Orion Camera View of Artemis II Liftoff](https://images.nasa.gov/details/art002m1200912222_Liftoff_1)
- [Orion Camera View of Artemis II Climb to Orbit](https://images.nasa.gov/details/art002m1200912237_SAJ-Jettison)
- [Artemis 1 Solar Array Wing Deploy and Inspection](https://images.nasa.gov/details/KSC-20200910-MH-FMX01_0001-Timelapse_Artemis_1_Solar_Array_Wing_Deploy-3258330)
