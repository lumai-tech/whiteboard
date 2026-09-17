"""Unit tests for process/requirements_gen.py physics-derived stubs (Phase 15)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest


# --- synthetic-data helpers ---

def _make_solution_space(scenarios: list[str], **overrides: Any) -> pd.DataFrame:
    rows = []
    for sc in scenarios:
        rows.append({
            "scenario": sc,
            "is_nominal": True,
            "feasible": True,
            "peak_decel_g": overrides.get("peak_decel_g", 8.5),
            "total_mass_kg": overrides.get("total_mass_kg", 95.0),
            "entry_mass_kg": overrides.get("entry_mass_kg", 100.0),
            "cost_parametric_GBP": 2_000_000.0,
            "cost_wbs_GBP": 1_900_000.0,
        })
    return pd.DataFrame(rows)


def _make_corridor() -> dict[str, Any]:
    return {
        "Stage_Ride": {
            "corridor_width_deg": 1.5,
            "sizing_trajectories": {
                "hf_sizing": {"heating_rate_W_m2": [1e6, 2e6, 3.5e6]},
            },
        },
        "Free_Flyer": {
            "corridor_width_deg": 1.0,
            "sizing_trajectories": {
                "hf_sizing": {"heating_rate_W_m2": [0.5e6, 1.2e6, 2.0e6]},
            },
        },
    }


def _make_mc() -> pd.DataFrame:
    n = 100
    return pd.DataFrame({
        "shot_id": list(range(n)),
        "terminal_velocity_ms": [7.0 + i * 0.01 for i in range(n)],
        "drs_deploy_alt_km": [4.0 + i * 0.005 for i in range(n)],
        "touchdown_lat_offset_m": [10.0 * (i - 50) for i in range(n)],
        "touchdown_lon_offset_m": [10.0 * (i - 50) for i in range(n)],
    })


def _make_trade() -> dict[str, Any]:
    return {
        "deorbit": {
            "Stage_Ride": {"delta_v_total_ms": 250.0},
            "Free_Flyer": {"delta_v_total_ms": 220.0},
        }
    }


def _make_vis() -> dict[str, Any]:
    return {
        "Stage_Ride": {
            "ESOC": {"total_contact_min": 8.0},
            "Svalbard": {"total_contact_min": 12.0},
        },
        "Free_Flyer": {
            "ESOC": {"total_contact_min": 6.5},
            "Svalbard": {"total_contact_min": 11.0},
        },
    }


@pytest.fixture
def patched_outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Patch process.requirements_gen._OUTPUTS_DIR to tmp_path."""
    import process.requirements_gen as rg
    monkeypatch.setattr(rg, "_OUTPUTS_DIR", tmp_path)
    return tmp_path


def _corridor_records() -> dict[str, Any]:
    """Corridor records as the pipeline now supplies them.

    `_derive_physics_stubs` no longer loads `entry_corridor.json` (ADR-0006 rule 3),
    so these tests read the fixture they wrote and pass it as a value. Semantics are
    unchanged: present when the test wrote one, `{}` when it did not.

    Note what this fixture could never have caught: it keys records by *concept*
    name ("Stage_Ride"), which is what the parquet's `scenario` column holds — while
    production keyed the artefact by *active-concept* name. The fixture encoded the
    correct-by-construction key, so TD-058 lived entirely in the integration between
    `_canonical_batch_scenarios` and the artefact, invisible to these tests.
    """
    import process.requirements_gen as rg
    path = rg._OUTPUTS_DIR / "entry_corridor.json"
    return json.loads(path.read_text()) if path.exists() else {}


def _write_all_outputs(path: Path) -> None:
    _make_solution_space(["Stage_Ride", "Free_Flyer"]).to_parquet(path / "solution_space.parquet")
    (path / "entry_corridor.json").write_text(json.dumps(_make_corridor()))
    _make_mc().to_parquet(path / "monte_carlo.parquet")
    (path / "trade_study.json").write_text(json.dumps(_make_trade()))
    (path / "visibility.json").write_text(json.dumps(_make_vis()))


# --- happy path ---

class TestHappyPath:
    def test_two_concepts_yield_18_stubs(self, patched_outputs: Path) -> None:
        _write_all_outputs(patched_outputs)
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        assert len(stubs) == 18

    def test_all_stubs_marked_auto_derived(self, patched_outputs: Path) -> None:
        _write_all_outputs(patched_outputs)
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        assert all(s["auto_derived"] is True for s in stubs)

    def test_all_stubs_have_derived_status_when_data_present(self, patched_outputs: Path) -> None:
        _write_all_outputs(patched_outputs)
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        assert all(s["status"] == "derived" for s in stubs)


# --- ECSS vocabulary ---

class TestECSSVocabulary:
    def test_every_verification_method_is_ecss(self, patched_outputs: Path) -> None:
        _write_all_outputs(patched_outputs)
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        valid = {"Analysis", "Test", "Inspection", "Demonstration"}
        for s in stubs:
            assert s["verification_method"] in valid, s


# --- stub IDs deterministic ---

class TestStubIDDeterminism:
    def test_short_code_mapping(self) -> None:
        from process.requirements_gen import _short_code
        assert _short_code("Stage_Ride") == "SR"
        assert _short_code("Free_Flyer") == "FF"
        assert _short_code("Custom") == "CU"

    def test_stage_ride_ids_present(self, patched_outputs: Path) -> None:
        _write_all_outputs(patched_outputs)
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        sr_ids = {s["id"] for s in stubs if s["id"].startswith("PHYS-SR-")}
        assert sr_ids == {f"PHYS-SR-{i:03d}" for i in range(1, 10)}

    def test_free_flyer_ids_present(self, patched_outputs: Path) -> None:
        _write_all_outputs(patched_outputs)
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        ff_ids = {s["id"] for s in stubs if s["id"].startswith("PHYS-FF-")}
        assert ff_ids == {f"PHYS-FF-{i:03d}" for i in range(1, 10)}


# --- source_step assignment (D-04) ---

class TestSourceStepAssignment:
    def test_stubs_1_through_6_are_step_1(self, patched_outputs: Path) -> None:
        _write_all_outputs(patched_outputs)
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        for s in stubs:
            n = int(s["id"].split("-")[-1])
            if 1 <= n <= 6:
                assert s["source_step"] == "step_1", s["id"]

    def test_stubs_7_through_9_are_step_2(self, patched_outputs: Path) -> None:
        _write_all_outputs(patched_outputs)
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        for s in stubs:
            n = int(s["id"].split("-")[-1])
            if 7 <= n <= 9:
                assert s["source_step"] == "step_2", s["id"]


# --- AG Grid schema match ---

class TestAGGridSchema:
    def test_every_stub_has_required_columns(self, patched_outputs: Path) -> None:
        _write_all_outputs(patched_outputs)
        from process.requirements_gen import _derive_physics_stubs
        required = {"id", "statement", "verification_method", "basis",
                    "level", "source_step", "status", "auto_derived"}
        for s in _derive_physics_stubs(_corridor_records()):
            assert required.issubset(s.keys()), f"Missing keys in {s['id']}: {required - s.keys()}"

    def test_level_is_string(self, patched_outputs: Path) -> None:
        _write_all_outputs(patched_outputs)
        from process.requirements_gen import _derive_physics_stubs
        for s in _derive_physics_stubs(_corridor_records()):
            assert s["level"] in {"L1", "L2"}, s


# --- missing source files ---

class TestMissingFiles:
    def test_no_solution_space_yields_zero_stubs(self, patched_outputs: Path) -> None:
        # tmp_path is empty
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        assert stubs == []

    def test_missing_corridor_makes_stubs_2_3_not_computed(self, patched_outputs: Path) -> None:
        # solution_space exists but entry_corridor.json does not
        _make_solution_space(["Stage_Ride"]).to_parquet(patched_outputs / "solution_space.parquet")
        _make_mc().to_parquet(patched_outputs / "monte_carlo.parquet")
        (patched_outputs / "trade_study.json").write_text(json.dumps(_make_trade()))
        (patched_outputs / "visibility.json").write_text(json.dumps(_make_vis()))
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        for s in stubs:
            n = int(s["id"].split("-")[-1])
            if n in (2, 3):
                assert s["status"] == "not_computed", s["id"]
            else:
                # rest derived (other concept-data files present)
                assert s["status"] == "derived", s["id"]

    def test_missing_mc_makes_stubs_4_5_6_not_computed(self, patched_outputs: Path) -> None:
        _make_solution_space(["Stage_Ride"]).to_parquet(patched_outputs / "solution_space.parquet")
        (patched_outputs / "entry_corridor.json").write_text(json.dumps(_make_corridor()))
        (patched_outputs / "trade_study.json").write_text(json.dumps(_make_trade()))
        (patched_outputs / "visibility.json").write_text(json.dumps(_make_vis()))
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        for s in stubs:
            n = int(s["id"].split("-")[-1])
            if n in (4, 5, 6):
                assert s["status"] == "not_computed", s["id"]


# --- NaN guard (REQS-04) ---

class TestNaNGuard:
    def test_nan_total_mass_yields_not_computed(self, patched_outputs: Path) -> None:
        df = _make_solution_space(["Stage_Ride"], total_mass_kg=float("nan"))
        df.to_parquet(patched_outputs / "solution_space.parquet")
        (patched_outputs / "entry_corridor.json").write_text(json.dumps(_make_corridor()))
        _make_mc().to_parquet(patched_outputs / "monte_carlo.parquet")
        (patched_outputs / "trade_study.json").write_text(json.dumps(_make_trade()))
        (patched_outputs / "visibility.json").write_text(json.dumps(_make_vis()))
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        s9 = next(s for s in stubs if s["id"].endswith("-009"))
        assert s9["status"] == "not_computed"
        assert "nan" not in s9["statement"].lower()

    def test_nan_corridor_width_yields_not_computed(self, patched_outputs: Path) -> None:
        _make_solution_space(["Stage_Ride"]).to_parquet(patched_outputs / "solution_space.parquet")
        (patched_outputs / "entry_corridor.json").write_text(json.dumps({
            "Stage_Ride": {"corridor_width_deg": None,
                           "sizing_trajectories": {"hf_sizing": {"heating_rate_W_m2": [1e6]}}}
        }))
        _make_mc().to_parquet(patched_outputs / "monte_carlo.parquet")
        (patched_outputs / "trade_study.json").write_text(json.dumps(_make_trade()))
        (patched_outputs / "visibility.json").write_text(json.dumps(_make_vis()))
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        s3 = next(s for s in stubs if s["id"].endswith("-003"))
        assert s3["status"] == "not_computed"
        assert "nan" not in s3["statement"].lower()

    def test_no_nan_in_any_statement(self, patched_outputs: Path) -> None:
        # Force all source data missing except solution_space
        from process.requirements_gen import _derive_physics_stubs
        # Only solution_space — others missing
        _make_solution_space(["Stage_Ride"]).to_parquet(patched_outputs / "solution_space.parquet")
        stubs = _derive_physics_stubs(_corridor_records())
        for s in stubs:
            assert "nan" not in s["statement"].lower(), s["id"]


# --- status enum constraint ---

class TestStatusEnum:
    def test_status_only_derived_or_not_computed(self, patched_outputs: Path) -> None:
        _write_all_outputs(patched_outputs)
        from process.requirements_gen import _derive_physics_stubs
        stubs = _derive_physics_stubs(_corridor_records())
        valid = {"derived", "not_computed"}
        for s in stubs:
            assert s["status"] in valid, s


class TestFrozenCorridorRecords:
    """The corridor arrives as a frozen Mapping, not a dict (TD-058).

    `EntryCorridorArtefact.record_for` returns a `MappingProxyType`, and its nested
    blocks are frozen too. The reader guarded on `isinstance(..., dict)`, which is
    False for every real record, so the peak-heat-flux stub recorded
    `not_computed` for all concepts while the corridor held the values.

    Both halves of that mattered and neither was visible alone: the records were
    also keyed by *active-concept* name, so even a correct type guard would have
    missed. These tests pin the type half; `tests/test_run_corridor.py` pins the
    key half.
    """

    def test_frozen_mapping_records_still_derive_both_stubs(
        self, patched_outputs: Path
    ) -> None:
        from types import MappingProxyType

        from process.requirements_gen import _derive_physics_stubs

        def freeze(value: Any) -> Any:
            if isinstance(value, dict):
                return MappingProxyType({k: freeze(v) for k, v in value.items()})
            if isinstance(value, list):
                return tuple(freeze(v) for v in value)
            return value

        _make_solution_space(["Stage_Ride"]).to_parquet(
            patched_outputs / "solution_space.parquet"
        )
        frozen = freeze(_make_corridor())
        assert not isinstance(frozen["Stage_Ride"], dict)

        stubs = _derive_physics_stubs(frozen)
        derived = {
            s["id"]: s
            for s in stubs
            if s.get("status") == "derived"
            and ("corridor" in str(s.get("basis", "")) or "heat flux" in str(s.get("statement", "")))
        }
        assert derived, (
            "no corridor stub derived from frozen Mapping records — the reader is "
            "guarding on `dict` again, so every real artefact silently yields "
            "not_computed (TD-058)"
        )
        statements = " ".join(s["statement"] for s in derived.values())
        assert "MW/m" in statements, "peak heat flux stub did not derive"
        assert "corridor width" in statements.lower(), "corridor width stub did not derive"

    def test_absent_corridor_records_remain_not_computed(
        self, patched_outputs: Path
    ) -> None:
        """No corridor for a concept is absent evidence, not a zero."""
        from process.requirements_gen import _derive_physics_stubs

        _make_solution_space(["Unknown_Concept"]).to_parquet(
            patched_outputs / "solution_space.parquet"
        )
        stubs = _derive_physics_stubs(_make_corridor())
        corridor_stubs = [
            s for s in stubs
            if "corridor" in str(s.get("basis", "")) or "heat flux" in str(s.get("label", ""))
        ]
        assert corridor_stubs
        assert all(s["status"] == "not_computed" for s in corridor_stubs)
