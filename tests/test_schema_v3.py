"""Tests for MISSION-01 / EXPORT-03: Pydantic v3 Optional schema blocks (Phase 11)."""
from __future__ import annotations

import textwrap
from pathlib import Path

import yaml

from schema.mission_model import (
    MissionModel,
    MissionPhaseEntry,
    RecoveryZone,
)

_MIN_VALID_V2 = textwrap.dedent("""\
    programme:
      name: "Test Programme"
      phase: MCR_prep
      gate_target: MCR
    missions:
      - name: TestConcept
        entry_mass_kg: 50.0
        diameter_m: 0.5
        height_m: 0.65
        cd: 1.05
        dry_mass_initial_kg: 45.0
        payload_mass_kg: 10.0
        tps_material: PICA_family
        trajectory_class: LEO_Nominal
    shared:
      orbit_alt_km: 400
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


_V3_PHASES_BLOCK = textwrap.dedent("""\
    mission_phases:
      - id: launch
        label: Launch
        duration_hrs: 0.5
        altitude_start_km: 0
        altitude_end_km: 400
      - id: orbit
        label: Orbit
        duration_days: 60
        altitude_start_km: 400
        altitude_end_km: 400
      - id: deorbit
        label: De-orbit
        duration_min: 15
        altitude_start_km: 400
        altitude_end_km: 120
      - id: entry
        label: Entry
        duration_min: 12
        altitude_start_km: 120
        altitude_end_km: 6
      - id: descent
        label: Descent
        duration_min: 8
        altitude_start_km: 6
        altitude_end_km: 0
""")


_V3_RECOVERY_BLOCK = textwrap.dedent("""\
    recovery_zone:
      centre_lat_deg: 51.5
      centre_lon_deg: -1.8
      max_radius_km: 50.0
""")


def test_v2_yaml_still_validates_unchanged() -> None:
    """EXPORT-03: existing v2 MISSION.yaml shape passes validate_mission()."""
    model = MissionModel.model_validate(yaml.safe_load(_MIN_VALID_V2))
    assert isinstance(model, MissionModel)


def test_v3_all_optional_default_none_when_absent() -> None:
    """MISSION-01: all 7 new Optional fields default to None when absent from YAML."""
    model = MissionModel.model_validate(yaml.safe_load(_MIN_VALID_V2))
    for field in (
        "mission_phases",
        "recovery_zone",
        "staffing_profile",
        "cost_rates_GBP",
        "launch",
        "wbs_tracks",
        "uncertainty_model",
    ):
        assert getattr(model, field) is None, f"{field} must default to None"


def test_v3_mission_phases_block_accepted() -> None:
    """DEORBIT-02 schema side: mission_phases parses into list[MissionPhaseEntry]."""
    yaml_text = _MIN_VALID_V2 + _V3_PHASES_BLOCK
    model = MissionModel.model_validate(yaml.safe_load(yaml_text))
    assert model.mission_phases is not None
    assert len(model.mission_phases) == 5
    assert all(isinstance(p, MissionPhaseEntry) for p in model.mission_phases)
    assert model.mission_phases[0].id == "launch"
    assert model.mission_phases[1].duration_days == 60
    assert model.mission_phases[2].duration_min == 15


def test_v3_mission_phases_extended_fields_accepted() -> None:
    """ConOps integration: extended optional mission phase fields parse without breaking v3."""
    yaml_text = _MIN_VALID_V2 + textwrap.dedent(
        """\
        mission_phases:
          - id: orbit
            label: Orbit
            duration_days: 60
            phase_type: operations
            owner: payload_ops
            host_role: power and thermal provider
            payload_role: biology operations
            entry_condition: payload commissioning complete
            exit_condition: de-orbit preparation start
            start_day: 5
            end_day: 65
            timing_basis: duration-derived
            linked_operational_states:
              - IDLE_HOLD
              - PRECHECK
            interface_focus:
              - thermal
              - power
        """
    )
    model = MissionModel.model_validate(yaml.safe_load(yaml_text))
    assert model.mission_phases is not None
    phase = model.mission_phases[0]
    assert phase.phase_type == "operations"
    assert phase.owner == "payload_ops"
    assert phase.linked_operational_states == ["IDLE_HOLD", "PRECHECK"]
    assert phase.interface_focus == ["thermal", "power"]
    assert phase.start_day == 5
    assert phase.end_day == 65


def test_v3_recovery_zone_block_accepted() -> None:
    """MISSION-01: recovery_zone parses into RecoveryZone instance."""
    yaml_text = _MIN_VALID_V2 + _V3_RECOVERY_BLOCK
    model = MissionModel.model_validate(yaml.safe_load(yaml_text))
    assert isinstance(model.recovery_zone, RecoveryZone)
    assert model.recovery_zone.centre_lat_deg == 51.5
    assert model.recovery_zone.max_radius_km == 50.0


def test_existing_root_mission_yaml_still_validates() -> None:
    """EXPORT-03 regression: actual MISSION.yaml at repo root passes validation."""
    raw = yaml.safe_load(Path("MISSION.yaml").read_text())
    model = MissionModel.model_validate(raw)
    assert isinstance(model, MissionModel)
