import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import company
import game_check
import orbit_game


def test_game_cutoff():
    sample = {
        "stage_idx": 1,
        "stage_fuel_t": 1,
        "alt_m": 200000,
        "v_radial_ms": 0,
        "v_tangential_ms": 7800,
    }
    assert orbit_game.step(sample, {})["throttle"] == 0
    assert orbit_game.step(sample | {"v_tangential_ms": 0}, {})["throttle"] == 1


def test_replay_hash_and_mass_variants(monkeypatch, tmp_path):
    monkeypatch.setattr(game_check, "DATA", tmp_path)
    for filename in ("mcp_get_catalog.json", "recovery.json", "event.json"):
        (tmp_path / filename).write_text("{}")
    monkeypatch.setattr(
        company, "exports", lambda *a, **kw: [{"design": "sample", "mass_t": 1}]
    )
    bp = {
        "dry_mass_t": 5,
        "stages": [{"dry_mass_t": 1}, {"dry_mass_t": 1}],
        "fairing": {"mass_t": 1},
    }
    sim = SimpleNamespace(
        load_vm_script=lambda source: orbit_game.step,
        dispersion_cases=range,
        build_vehicle=lambda stages, fairing, mass: {
            "stages": stages,
            "fairing": fairing,
        },
        sweep=lambda step, vehicle, cases: (
            len(cases),
            [{"outcome": "orbit"} for _ in cases],
        ),
    )
    monkeypatch.setattr(game_check, "setup", lambda path: (sim, bp, {}))
    game_check.replay(tmp_path, 2)
    result = json.loads((tmp_path / "own-2.json").read_text())
    assert (
        result["sha256"]
        == hashlib.sha256(Path(orbit_game.__file__).read_bytes()).hexdigest()
    )
    assert [r["extra_mass_stage"] for r in result["results"]] == [None, 0, 1]
    assert all(r["passed"] == 2 for r in result["results"])
