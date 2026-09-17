"""Unit tests for process/validate.py — 7 semantic validation rules."""
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
import yaml

from process.validate import _inject_legacy_architecture, validate_mission
from schema.mission_model import MissionModel

# ---------------------------------------------------------------------------
# Minimal valid MISSION.yaml base (all 7 checks pass)
# ---------------------------------------------------------------------------
_VALID_YAML = textwrap.dedent("""\
    programme:
      name: "Test Programme"
      phase: MCR_prep
      gate_target: MCR

    decisions:
      - id: DEC-001
        title: "Architecture"
        status: open
        lrc: MCR
        owner: "mission_architect"
        fallback: "Option A"

    missions:
      - name: Test_Scenario
        entry_mass_kg: 20.0
        diameter_m: 0.30
        height_m: 0.35
        cd: 1.05
        dry_mass_initial_kg: 18.0
        payload_mass_kg: 8.0
        avionics_mass_kg: 1.2
        battery_mass_kg: 1.5
        tps_material: PICA_family
        trajectory_class: LEO_Nominal
        architecture: stage_ride

    shared:
      orbit_alt_km: 550.0

    trade_study:
      allow_inconsistent_ahp: false
      selection_rule: "Maximise MAUT"
      moes:
        - name: mass_efficiency
          weight: 0.50
        - name: thermal_margin
          weight: 0.50

    methods:
      trajectory:
        entry_integrator: smith_ballistic
      thermal:
        heating_relation: sutton_graves
        tps_sizing_method: hybrid_hbi_recession
      mass:
        structural_method: structural_fraction
        recovery_method: recovery_parachute
        closure_method: closed_loop
""")


def _write_mission(tmp_path: object, content: str) -> str:
    path = tmp_path / "MISSION.yaml"  # type: ignore[operator]
    path.write_text(content)
    return str(path)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_valid_mission_passes(tmp_path: object) -> None:
    path = _write_mission(tmp_path, _VALID_YAML)
    mission = validate_mission(path)
    assert mission is not None


def test_trade_weights_sum_failure(tmp_path: object, capsys: object) -> None:
    # Change first weight 0.50 → 0.57: sum becomes 0.57+0.50=1.07 (exceeds ±0.01 tolerance)
    bad = _VALID_YAML.replace("weight: 0.50", "weight: 0.57", 1)
    path = _write_mission(tmp_path, bad)
    with pytest.raises(SystemExit):
        validate_mission(path)
    captured = capsys.readouterr()  # type: ignore[union-attr]
    assert "trade_study.moes" in captured.err


def test_open_decision_missing_fallback(tmp_path: object, capsys: object) -> None:
    import re
    # Remove the fallback line regardless of leading whitespace
    bad = re.sub(r"\n\s*fallback:[^\n]*", "", _VALID_YAML)
    path = _write_mission(tmp_path, bad)
    with pytest.raises(SystemExit):
        validate_mission(path)
    captured = capsys.readouterr()  # type: ignore[union-attr]
    assert "DEC-001" in captured.err
    assert "fallback" in captured.err


def test_unknown_owner_fails(tmp_path: object, capsys: object) -> None:
    bad = _VALID_YAML.replace('owner: "mission_architect"', 'owner: "unknown"')
    path = _write_mission(tmp_path, bad)
    with pytest.raises(SystemExit):
        validate_mission(path)
    captured = capsys.readouterr()  # type: ignore[union-attr]
    assert "owner" in captured.err


def test_unknown_method_fails(tmp_path: object, capsys: object) -> None:
    bad = _VALID_YAML.replace(
        "entry_integrator: smith_ballistic",
        "entry_integrator: nonexistent_method",
    )
    path = _write_mission(tmp_path, bad)
    with pytest.raises(SystemExit):
        validate_mission(path)
    captured = capsys.readouterr()  # type: ignore[union-attr]
    assert "nonexistent_method" in captured.err


def test_unknown_tps_material_fails(tmp_path: object, capsys: object) -> None:
    bad = _VALID_YAML.replace("tps_material: PICA_family", "tps_material: UNKNOWN_MATERIAL")
    path = _write_mission(tmp_path, bad)
    with pytest.raises(SystemExit):
        validate_mission(path)
    captured = capsys.readouterr()  # type: ignore[union-attr]
    assert "UNKNOWN_MATERIAL" in captured.err


def test_unknown_trajectory_class_fails(tmp_path: object, capsys: object) -> None:
    bad = _VALID_YAML.replace("trajectory_class: LEO_Nominal", "trajectory_class: UNKNOWN_CLASS")
    path = _write_mission(tmp_path, bad)
    with pytest.raises(SystemExit):
        validate_mission(path)
    captured = capsys.readouterr()  # type: ignore[union-attr]
    assert "UNKNOWN_CLASS" in captured.err


# ---------------------------------------------------------------------------
# Minimal v3 MISSION.yaml with Stage_Ride + Free_Flyer (no architecture: field)
# Used for ARCH-05 legacy injection tests.
# ---------------------------------------------------------------------------
_LEGACY_V3_YAML = textwrap.dedent("""\
    programme:
      name: "Test Programme"
      phase: MCR_prep
      gate_target: MCR

    decisions:
      - id: DEC-001
        title: "Architecture"
        status: open
        lrc: MCR
        owner: "mission_architect"
        fallback: "Option A"

    missions:
      - name: Stage_Ride
        entry_mass_kg: 20.0
        diameter_m: 0.30
        height_m: 0.35
        cd: 1.05
        dry_mass_initial_kg: 18.0
        payload_mass_kg: 8.0
        avionics_mass_kg: 1.2
        battery_mass_kg: 1.5
        tps_material: PICA_family
        trajectory_class: LEO_Nominal
      - name: Free_Flyer
        entry_mass_kg: 25.0
        diameter_m: 0.40
        height_m: 0.45
        cd: 1.05
        dry_mass_initial_kg: 22.0
        payload_mass_kg: 10.0
        avionics_mass_kg: 1.5
        battery_mass_kg: 2.0
        tps_material: PICA_family
        trajectory_class: LEO_Nominal

    shared:
      orbit_alt_km: 550.0

    trade_study:
      allow_inconsistent_ahp: false
      selection_rule: "Maximise MAUT"
      moes:
        - name: mass_efficiency
          weight: 0.50
        - name: thermal_margin
          weight: 0.50

    methods:
      trajectory:
        entry_integrator: smith_ballistic
      thermal:
        heating_relation: sutton_graves
        tps_sizing_method: hybrid_hbi_recession
      mass:
        structural_method: structural_fraction
        recovery_method: recovery_parachute
        closure_method: closed_loop
""")


def _make_minimal_mission_model(missions: list[dict]) -> "MissionModel":  # type: ignore[name-defined]
    """Build a MissionModel directly via Pydantic for unit-testing injection functions."""
    data: dict = {
        "programme": {"name": "T", "phase": "MCR_prep", "gate_target": "MCR"},
        "missions": missions,
        "shared": {"orbit_alt_km": 550.0},
        "methods": {
            "trajectory": {"entry_integrator": "smith_ballistic"},
            "thermal": {
                "heating_relation": "sutton_graves",
                "tps_sizing_method": "hybrid_hbi_recession",
            },
            "mass": {
                "structural_method": "structural_fraction",
                "recovery_method": "recovery_parachute",
                "closure_method": "closed_loop",
            },
        },
    }
    return MissionModel.model_validate(data)


def _minimal_mc_dict(name: str) -> dict:
    return {
        "name": name,
        "entry_mass_kg": 20.0,
        "diameter_m": 0.3,
        "height_m": 0.35,
        "cd": 1.05,
        "dry_mass_initial_kg": 18.0,
        "payload_mass_kg": 8.0,
        "tps_material": "PICA_family",
        "trajectory_class": "LEO_Nominal",
    }


# ---------------------------------------------------------------------------
# Phase 18 / ARCH-05 — _inject_legacy_architecture tests
# ---------------------------------------------------------------------------

def test_inject_legacy_architecture_stage_ride() -> None:
    """Test 1: Stage_Ride with no architecture → inferred STAGE_RIDE + DeprecationWarning."""
    model = _make_minimal_mission_model([_minimal_mc_dict("Stage_Ride")])
    with pytest.warns(DeprecationWarning, match="architecture: field absent"):
        _inject_legacy_architecture(model)
    assert model.missions[0].architecture == "stage_ride"


def test_inject_legacy_architecture_free_flyer() -> None:
    """Test 2: Free_Flyer with no architecture → inferred FREE_FLYER_TUG + DeprecationWarning."""
    model = _make_minimal_mission_model([_minimal_mc_dict("Free_Flyer")])
    with pytest.warns(DeprecationWarning):
        _inject_legacy_architecture(model)
    assert model.missions[0].architecture == "free_flyer_tug"


def test_inject_legacy_architecture_unknown_raises() -> None:
    """Test 3: Mystery_Concept with no architecture → ValueError (no legacy match)."""
    model = _make_minimal_mission_model([_minimal_mc_dict("Mystery_Concept")])
    with pytest.raises(ValueError, match="Mystery_Concept"):
        _inject_legacy_architecture(model)


def test_inject_legacy_architecture_already_set_no_warning() -> None:
    """Test 4: Already-set architecture is left unchanged; no DeprecationWarning emitted."""
    mc_dict = _minimal_mc_dict("Stage_Ride")
    mc_dict["architecture"] = "hosted_cubelab_iod"
    model = _make_minimal_mission_model([mc_dict])
    # Should not warn — architecture already set
    with pytest.warns(DeprecationWarning) as record:
        # Emit a dummy unrelated warning so the context manager doesn't fail on zero warnings
        import warnings
        warnings.warn("unrelated", DeprecationWarning, stacklevel=1)
        _inject_legacy_architecture(model)
    arch_warns = [w for w in record if "architecture: field absent" in str(w.message)]
    assert len(arch_warns) == 0
    assert model.missions[0].architecture == "hosted_cubelab_iod"


def test_validate_mission_legacy_yaml_injects_architecture(tmp_path: object) -> None:
    """Test 5 / ARCH-05: validate_mission on legacy v3 YAML injects architecture for both concepts.

    Emits exactly 2 DeprecationWarnings (one per concept) and returns populated architecture fields.
    """
    path = _write_mission(tmp_path, _LEGACY_V3_YAML)
    import warnings
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        model = validate_mission(path)
    arch_warns = [
        w for w in caught
        if issubclass(w.category, DeprecationWarning) and "architecture: field absent" in str(w.message)
    ]
    assert len(arch_warns) == 2, f"Expected 2 architecture warnings, got {len(arch_warns)}"
    assert model.missions[0].architecture == "stage_ride"
    assert model.missions[1].architecture == "free_flyer_tug"


def test_rocketlab_electron_yaml_stage_disposal() -> None:
    """Test 6: rocketlab_electron.yaml loads as YAML with the 4 required stage_disposal keys.

    stage_disposal lives under products[0].performance.stage_disposal per the Product schema.
    """
    yaml_path = Path("data/catalogue/launch/rocketlab_electron.yaml")
    assert yaml_path.exists(), "data/catalogue/launch/rocketlab_electron.yaml must exist"
    with open(yaml_path) as f:
        data = yaml.safe_load(f)
    sd = data["products"][0]["performance"]["stage_disposal"]
    assert "disposal_alt_km" in sd
    assert "nominal_disposal_fpa_deg" in sd
    assert "fpa_1sigma_deg" in sd
    assert "targeting_1sigma_km" in sd
