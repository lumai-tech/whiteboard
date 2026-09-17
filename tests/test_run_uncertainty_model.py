"""Tests for Phase 17 / D-03 — process.run._load_uncertainty_model with 3-level merge.

Priority chain (lowest to highest):
    yaml_defaults  <  programme uncertainty_model  <  concept uncertainty_model_overrides.<name>
"""
from __future__ import annotations

import textwrap
from typing import Any

import pytest
import yaml

from schema.mission_model import MissionModel


_BASE_YAML = textwrap.dedent("""\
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


def _build_mission(extra_yaml: str = "") -> Any:
    text = _BASE_YAML + extra_yaml
    return MissionModel.model_validate(yaml.safe_load(text))


class TestBackwardCompat:
    def test_concept_none_returns_yaml_defaults_only_when_no_overrides(self) -> None:
        """concept=None + no programme block: result == YAML defaults from data/uncertainty_models.yaml."""
        from process.run import _load_uncertainty_model
        mission = _build_mission()
        u = _load_uncertainty_model(mission)
        # data/uncertainty_models.yaml.default values
        assert u.eip_fpa_sigma_deg == pytest.approx(0.3)
        assert u.eip_velocity_sigma_ms == pytest.approx(50.0)
        assert u.mass_sigma_pct == pytest.approx(3.0)
        assert u.cd_sigma_pct == pytest.approx(5.0)
        assert u.density_sigma_pct == pytest.approx(15.0)
        # mc_seed defaults from dataclass (not in yaml defaults but in dataclass default 42)
        assert u.mc_seed == 42

    def test_concept_none_applies_programme_overrides(self) -> None:
        """concept=None: programme uncertainty_model wins over yaml defaults — pre-existing behaviour."""
        from process.run import _load_uncertainty_model
        prog_yaml = textwrap.dedent("""\
            uncertainty_model:
              eip_fpa_sigma_deg: 0.5
              mass_sigma_pct: 1.5
        """)
        mission = _build_mission(prog_yaml)
        u = _load_uncertainty_model(mission)
        assert u.eip_fpa_sigma_deg == pytest.approx(0.5)
        assert u.mass_sigma_pct == pytest.approx(1.5)
        # other fields fall back to yaml defaults
        assert u.cd_sigma_pct == pytest.approx(5.0)


class TestThreeLevelMerge:
    def test_concept_specific_overrides_win(self) -> None:
        """concept='Stage_Ride': concept block beats programme block beats yaml defaults."""
        from process.run import _load_uncertainty_model
        prog_yaml = textwrap.dedent("""\
            uncertainty_model:
              eip_fpa_sigma_deg: 0.5
              mass_sigma_pct: 1.5
            uncertainty_model_overrides:
              Stage_Ride:
                eip_fpa_sigma_deg: 0.4
                mass_sigma_pct: 2.0
              Free_Flyer:
                eip_fpa_sigma_deg: 0.25
                mass_sigma_pct: 4.0
        """)
        mission = _build_mission(prog_yaml)
        u_stage = _load_uncertainty_model(mission, concept="Stage_Ride")
        u_free = _load_uncertainty_model(mission, concept="Free_Flyer")
        assert u_stage.eip_fpa_sigma_deg == pytest.approx(0.4)
        assert u_stage.mass_sigma_pct == pytest.approx(2.0)
        assert u_free.eip_fpa_sigma_deg == pytest.approx(0.25)
        assert u_free.mass_sigma_pct == pytest.approx(4.0)
        # cd_sigma_pct not overridden anywhere — falls through to yaml default
        assert u_stage.cd_sigma_pct == pytest.approx(5.0)

    def test_unknown_concept_falls_back_gracefully(self) -> None:
        """concept name absent from overrides: behaves identically to concept=None."""
        from process.run import _load_uncertainty_model
        prog_yaml = textwrap.dedent("""\
            uncertainty_model:
              eip_fpa_sigma_deg: 0.5
            uncertainty_model_overrides:
              Stage_Ride:
                eip_fpa_sigma_deg: 0.4
        """)
        mission = _build_mission(prog_yaml)
        u_unknown = _load_uncertainty_model(mission, concept="Free_Flyer")
        u_none = _load_uncertainty_model(mission)
        assert u_unknown.eip_fpa_sigma_deg == u_none.eip_fpa_sigma_deg == pytest.approx(0.5)

    def test_concept_provided_but_overrides_block_absent(self) -> None:
        """concept supplied but mission has no uncertainty_model_overrides: concept=None equivalent."""
        from process.run import _load_uncertainty_model
        prog_yaml = textwrap.dedent("""\
            uncertainty_model:
              eip_fpa_sigma_deg: 0.5
        """)
        mission = _build_mission(prog_yaml)
        u_with = _load_uncertainty_model(mission, concept="Stage_Ride")
        u_none = _load_uncertainty_model(mission)
        assert u_with.eip_fpa_sigma_deg == u_none.eip_fpa_sigma_deg
        assert u_with.cd_sigma_pct == u_none.cd_sigma_pct

    def test_mc_seed_not_overridable_per_concept(self) -> None:
        """Concept blocks cannot override mc_seed (filtered or schema-excluded)."""
        from process.run import _load_uncertainty_model
        prog_yaml = textwrap.dedent("""\
            uncertainty_model:
              mc_seed: 42
            uncertainty_model_overrides:
              Stage_Ride:
                eip_fpa_sigma_deg: 0.4
                mc_seed: 999
        """)
        mission = _build_mission(prog_yaml)
        u_stage = _load_uncertainty_model(mission, concept="Stage_Ride")
        # Even if mc_seed leaks in via extra='allow' on the dict, the
        # concept-level override of mc_seed must not change the seed used
        # for MC reproducibility — programme value (42) must win.
        assert u_stage.mc_seed == 42

    def test_concept_none_byte_identical_to_old_behaviour_with_overrides_present(self) -> None:
        """Backwards-compatibility: concept=None must ignore the uncertainty_model_overrides block entirely."""
        from process.run import _load_uncertainty_model
        prog_yaml = textwrap.dedent("""\
            uncertainty_model:
              eip_fpa_sigma_deg: 0.5
            uncertainty_model_overrides:
              Stage_Ride:
                eip_fpa_sigma_deg: 999.0
        """)
        mission = _build_mission(prog_yaml)
        u = _load_uncertainty_model(mission)
        # Programme value, not the concept value
        assert u.eip_fpa_sigma_deg == pytest.approx(0.5)


def test_signature_accepts_concept_kwarg() -> None:
    """Sanity: function accepts concept as keyword argument."""
    import inspect
    from process.run import _load_uncertainty_model
    sig = inspect.signature(_load_uncertainty_model)
    assert "concept" in sig.parameters
    assert sig.parameters["concept"].default is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
