"""Tests for Phase 17 / D-03 — UncertaintyModelSchema + UncertaintyModelOverrides
plus the new MissionModel.uncertainty_model_overrides Optional field.
"""
from __future__ import annotations

import textwrap

import pytest
import yaml

from schema.mission_model import (
    MissionModel,
    UncertaintyModelOverrides,
    UncertaintyModelSchema,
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


class TestUncertaintyModelSchema:
    def test_all_six_sigma_fields_exist_and_are_optional(self) -> None:
        # Constructible with no args (every field Optional[float] = None)
        s = UncertaintyModelSchema()
        for field_name in (
            "eip_fpa_sigma_deg",
            "eip_velocity_sigma_ms",
            "eip_altitude_sigma_km",
            "mass_sigma_pct",
            "cd_sigma_pct",
            "density_sigma_pct",
        ):
            assert hasattr(s, field_name), f"missing field {field_name}"
            assert getattr(s, field_name) is None

    def test_mc_seed_NOT_in_schema(self) -> None:
        """mc_seed is programme-global only — must not appear on the override schema."""
        # If someone tries to set mc_seed it should be silently ignored (extra='ignore')
        s = UncertaintyModelSchema()
        assert not hasattr(s, "mc_seed") or getattr(s, "mc_seed", None) is None
        # Field set must not include mc_seed
        assert "mc_seed" not in UncertaintyModelSchema.model_fields

    def test_partial_field_set_accepted(self) -> None:
        s = UncertaintyModelSchema(eip_fpa_sigma_deg=0.4, mass_sigma_pct=2.0)
        assert s.eip_fpa_sigma_deg == 0.4
        assert s.mass_sigma_pct == 2.0
        assert s.cd_sigma_pct is None


class TestUncertaintyModelOverrides:
    def test_extra_allow_accepts_arbitrary_concept_keys(self) -> None:
        """extra='allow' lets concept names like 'Stage_Ride' / 'Free_Flyer' be supplied."""
        o = UncertaintyModelOverrides(
            **{
                "Stage_Ride": {"eip_fpa_sigma_deg": 0.4, "mass_sigma_pct": 2.0},
                "Free_Flyer": {"eip_fpa_sigma_deg": 0.25, "mass_sigma_pct": 4.0},
            }
        )
        # Pydantic v2 stores extras on __pydantic_extra__
        extras = getattr(o, "__pydantic_extra__", None) or {}
        assert "Stage_Ride" in extras
        assert "Free_Flyer" in extras
        assert extras["Stage_Ride"]["eip_fpa_sigma_deg"] == 0.4
        assert extras["Free_Flyer"]["mass_sigma_pct"] == 4.0

    def test_unknown_concept_does_not_raise(self) -> None:
        # arbitrary extra concept key — should not raise ValidationError
        o = UncertaintyModelOverrides(
            **{"Some_Future_Concept": {"eip_fpa_sigma_deg": 0.1}}
        )
        extras = getattr(o, "__pydantic_extra__", None) or {}
        assert "Some_Future_Concept" in extras


class TestMissionModelOverridesField:
    def test_field_defaults_to_none_when_block_absent(self) -> None:
        m = MissionModel.model_validate(yaml.safe_load(_MIN_VALID_V2))
        assert m.uncertainty_model_overrides is None

    def test_field_parses_when_block_present(self) -> None:
        yaml_with_overrides = _MIN_VALID_V2 + textwrap.dedent("""\
            uncertainty_model_overrides:
              Stage_Ride:
                eip_fpa_sigma_deg: 0.4
                mass_sigma_pct: 2.0
              Free_Flyer:
                eip_fpa_sigma_deg: 0.25
                mass_sigma_pct: 4.0
        """)
        m = MissionModel.model_validate(yaml.safe_load(yaml_with_overrides))
        assert m.uncertainty_model_overrides is not None
        extras = getattr(m.uncertainty_model_overrides, "__pydantic_extra__", None) or {}
        assert "Stage_Ride" in extras
        assert "Free_Flyer" in extras

    def test_existing_root_mission_yaml_still_validates(self) -> None:
        """Backward compatibility — root MISSION.yaml must still validate."""
        from pathlib import Path
        raw = yaml.safe_load(Path("MISSION.yaml").read_text())
        m = MissionModel.model_validate(raw)
        assert isinstance(m, MissionModel)


def test_imports_resolve() -> None:
    """Sanity: classes are importable from schema.mission_model."""
    assert UncertaintyModelSchema is not None
    assert UncertaintyModelOverrides is not None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
