"""Unit tests for analyses/structures/thermal_budget.py (Phase 24 / BUDGET-02).

RED phase of the TDD cycle for the 5-phase payload thermal budget. The function
under test is `payload_thermal_budget()` and the contract verified here matches
D-07 through D-12 in 24-CONTEXT.md.
"""
from __future__ import annotations

import pytest

from analyses.structures.thermal_budget import AVAILABLE_METHODS, payload_thermal_budget
from analyses.types import PayloadThermalBudgetResult, ThermalOrbitalResult, TPSResult
from schema.mission_model import PayloadBlock


def _build_payload(
    temp_max_K: float = 310.0,  # noqa: N803  # K = Kelvin
    temp_min_K: float = 274.0,  # noqa: N803  # K = Kelvin
    survival_max_K: float | None = None,  # noqa: N803  # K = Kelvin
    survival_min_K: float | None = None,  # noqa: N803  # K = Kelvin
) -> PayloadBlock:
    """Default biology payload: 274..310 K limits (REQ-09 nominal)."""
    envelope = None
    if survival_max_K is not None and survival_min_K is not None:
        envelope = {
            "name": "test",
            "science_quality": {
                "min_K": temp_min_K,
                "max_K": temp_max_K,
                "kind": "hard_stop",
                "source": "test.science",
            },
            "survival": {
                "min_K": survival_min_K,
                "max_K": survival_max_K,
                "kind": "hard_stop",
                "source": "test.survival",
            },
            "storage": {
                "min_K": temp_min_K,
                "max_K": temp_max_K,
                "kind": "hard_stop",
                "source": "test.storage",
            },
        }
    return PayloadBlock(
        mass_kg=2.0,
        volume_m3=0.005,
        biology_min_duration_days=28.0,
        temperature_limits_K=(temp_min_K, temp_max_K),
        requirement_envelope=envelope,
    )


def _build_thermal_orbital(
    equilibrium_T_K: float = 290.0,  # noqa: N803  # K = Kelvin
) -> ThermalOrbitalResult:
    return ThermalOrbitalResult(
        equilibrium_T_K=equilibrium_T_K,
        q_absorbed_W=100.0,
        q_emitted_W=100.0,
        heater_power_W=0.0,
        thermal_ctrl_mass_kg=0.5,
    )


def _build_tps_result(thickness_m: float = 0.02) -> TPSResult:
    return TPSResult(
        tps_thickness_m=thickness_m,
        tps_areal_density_kg_m2=10.0,
        forebody_tps_mass_kg=2.0,
        backshell_tps_mass_kg=0.5,
        total_tps_mass_kg=2.5,
        recession_depth_m=0.005,
        hbi_thickness_m=0.001,
        feasible=True,
        constraint_violated=None,
    )


# Reasonable nominal inputs for a feasible Free_Flyer biology recovery design.
# Low peak flux (1e4 W/m^2) + thin TPS keeps bondline T inside (274, 310) for
# `test_within_limits_true_for_feasible_design`.
_NOMINAL_PEAK_HEAT_FLUX_W_M2 = 1.0e4
_NOMINAL_TPS_K_W_MK = 0.06  # PICA — matches data/catalogue/tps/ablative_materials.yaml
_NOMINAL_TPS_THICKNESS_M = 0.02


class TestPayloadThermalBudget:
    """Contract tests for payload_thermal_budget() (BUDGET-02 D-07..D-12)."""

    # --- D-11: None for Stage_Ride and Hosted_IOD (no recovery capsule) ---

    def test_returns_none_for_stage_ride(self) -> None:
        result = payload_thermal_budget(
            thermal_orbital=_build_thermal_orbital(),
            tps_result=_build_tps_result(),
            payload=_build_payload(),
            tps_k_W_mK=_NOMINAL_TPS_K_W_MK,
            peak_heat_flux_W_m2=_NOMINAL_PEAK_HEAT_FLUX_W_M2,
            architecture="stage_ride",
        )
        assert result is None

    def test_returns_none_for_hosted_iod(self) -> None:
        result = payload_thermal_budget(
            thermal_orbital=_build_thermal_orbital(),
            tps_result=_build_tps_result(),
            payload=_build_payload(),
            tps_k_W_mK=_NOMINAL_TPS_K_W_MK,
            peak_heat_flux_W_m2=_NOMINAL_PEAK_HEAT_FLUX_W_M2,
            architecture="hosted_iod",
        )
        assert result is None

    # --- D-09: Returns a PayloadThermalBudgetResult for the three recovery architectures ---

    def test_returns_result_for_free_flyer_inhouse(self) -> None:
        result = payload_thermal_budget(
            thermal_orbital=_build_thermal_orbital(),
            tps_result=_build_tps_result(),
            payload=_build_payload(),
            tps_k_W_mK=_NOMINAL_TPS_K_W_MK,
            peak_heat_flux_W_m2=_NOMINAL_PEAK_HEAT_FLUX_W_M2,
            architecture="free_flyer_inhouse",
        )
        assert isinstance(result, PayloadThermalBudgetResult)

    def test_returns_result_for_free_flyer_tug(self) -> None:
        result = payload_thermal_budget(
            thermal_orbital=_build_thermal_orbital(),
            tps_result=_build_tps_result(),
            payload=_build_payload(),
            tps_k_W_mK=_NOMINAL_TPS_K_W_MK,
            peak_heat_flux_W_m2=_NOMINAL_PEAK_HEAT_FLUX_W_M2,
            architecture="free_flyer_tug",
        )
        assert result is not None
        assert isinstance(result, PayloadThermalBudgetResult)

    def test_returns_result_for_free_flyer_bus(self) -> None:
        result = payload_thermal_budget(
            thermal_orbital=_build_thermal_orbital(),
            tps_result=_build_tps_result(),
            payload=_build_payload(),
            tps_k_W_mK=_NOMINAL_TPS_K_W_MK,
            peak_heat_flux_W_m2=_NOMINAL_PEAK_HEAT_FLUX_W_M2,
            architecture="free_flyer_bus",
        )
        assert result is not None
        assert isinstance(result, PayloadThermalBudgetResult)

    # --- D-09 Phase 1: Launch bounds 288 K ± 5 K ---

    def test_launch_phase_bounds_match_d09(self) -> None:
        result = payload_thermal_budget(
            thermal_orbital=_build_thermal_orbital(),
            tps_result=_build_tps_result(),
            payload=_build_payload(),
            tps_k_W_mK=_NOMINAL_TPS_K_W_MK,
            peak_heat_flux_W_m2=_NOMINAL_PEAK_HEAT_FLUX_W_M2,
            architecture="free_flyer_inhouse",
        )
        assert result is not None
        assert result.launch_T_min_K == pytest.approx(283.0)
        assert result.launch_T_max_K == pytest.approx(293.0)

    # --- D-09 Phase 2: Cruise centred on orbital equilibrium ± delta ---

    def test_cruise_phase_centred_on_orbital_equilibrium(self) -> None:
        result = payload_thermal_budget(
            thermal_orbital=_build_thermal_orbital(equilibrium_T_K=290.0),
            tps_result=_build_tps_result(),
            payload=_build_payload(),
            tps_k_W_mK=_NOMINAL_TPS_K_W_MK,
            peak_heat_flux_W_m2=_NOMINAL_PEAK_HEAT_FLUX_W_M2,
            architecture="free_flyer_inhouse",
            structure_delta_T_K=15.0,
        )
        assert result is not None
        assert result.cruise_T_min_K == pytest.approx(275.0)
        assert result.cruise_T_max_K == pytest.approx(305.0)

    # --- D-09 Phase 5: Recovery at UTTR ambient 308 K ---

    def test_recovery_uses_uttr_ambient_308K(self) -> None:  # noqa: N802  # K = Kelvin
        result = payload_thermal_budget(
            thermal_orbital=_build_thermal_orbital(),
            tps_result=_build_tps_result(),
            payload=_build_payload(),
            tps_k_W_mK=_NOMINAL_TPS_K_W_MK,
            peak_heat_flux_W_m2=_NOMINAL_PEAK_HEAT_FLUX_W_M2,
            architecture="free_flyer_inhouse",
        )
        assert result is not None
        assert result.recovery_T_max_K == pytest.approx(308.0)

    # --- within_limits aggregation ---

    def test_within_limits_true_for_feasible_design(self) -> None:
        # Wide payload limits (270..400) + tuned entry heat flux + thin TPS →
        # all phase temps inside [270, 400].
        # Sanity check of the bondline math at these inputs:
        #   T_surface  = (2e3 / (0.85 * 5.67e-8)) ** 0.25 ≈ 451 K
        #   ΔT_TPS     = 2e3 * 0.005 / 0.06             ≈ 167 K
        #   bondline_T ≈ 285 K  (lands inside 270..400)
        # Other phases: launch 283..293, cruise 280..300, descent 278,
        # recovery 308 — all inside 270..400.
        result = payload_thermal_budget(
            thermal_orbital=_build_thermal_orbital(equilibrium_T_K=290.0),
            tps_result=_build_tps_result(thickness_m=0.005),
            payload=_build_payload(temp_min_K=270.0, temp_max_K=400.0),
            tps_k_W_mK=0.06,
            peak_heat_flux_W_m2=2.0e3,
            architecture="free_flyer_inhouse",
            structure_delta_T_K=10.0,
        )
        assert result is not None
        assert result.within_limits is True

    # --- D-10: payload.temperature_limits_K[1] replaces the hardcoded 450 K ---

    def test_entry_bondline_uses_payload_temperature_limit_not_hardcoded_450K(  # noqa: N802  # K = Kelvin
        self,
    ) -> None:
        """D-10 closure proof.

        Sanity-checked bondline math:
          peak_heat_flux = 1e4 W/m^2, thickness = 0.002 m, k = 0.06 W/(m K)
          T_surface  = (1e4 / (0.85 * 5.67e-8)) ** 0.25 ≈ 674.9 K
          ΔT_TPS     = 1e4 * 0.002 / 0.06              ≈ 333.3 K
          bondline_T ≈ 341.6 K

        341.6 K lands inside the (310, 400) split window.

        Test invariant: swapping payload limit max from 310 → 400 must flip
        within_limits from False → True. This proves the function reads
        payload.temperature_limits_K[1] rather than a hardcoded 450 K — a
        hardcoded 450 K would never see the limit change.

        Plan 24-03 originally specified peak=1e5, thickness=0.05 which gives
        ΔT_TPS = 83333 K (1e5 * 0.05 / 0.06 — the plan rounded the arithmetic
        by 100x). The parameters below are tuned to the same physics so the
        bondline lands physically in the (310, 400) window.
        """
        peak_flux = 1.0e4
        thickness = 0.002
        k = 0.06
        tps = _build_tps_result(thickness_m=thickness)
        # Use a payload-min low enough to not trip cruise/launch/recovery,
        # and a cruise equilibrium that is also inside both windows.
        thermal_orbital = _build_thermal_orbital(equilibrium_T_K=290.0)

        # Case A: payload max = 310 → bondline 367 > 310 → within_limits False
        result_tight = payload_thermal_budget(
            thermal_orbital=thermal_orbital,
            tps_result=tps,
            payload=_build_payload(temp_min_K=260.0, temp_max_K=310.0),
            tps_k_W_mK=k,
            peak_heat_flux_W_m2=peak_flux,
            architecture="free_flyer_inhouse",
            structure_delta_T_K=10.0,
        )
        assert result_tight is not None
        assert result_tight.within_limits is False

        # Case B: payload max = 400 → bondline 367 < 400 → within_limits True
        # (also expand min so launch/cruise/recovery all fit)
        result_loose = payload_thermal_budget(
            thermal_orbital=thermal_orbital,
            tps_result=tps,
            payload=_build_payload(temp_min_K=260.0, temp_max_K=400.0),
            tps_k_W_mK=k,
            peak_heat_flux_W_m2=peak_flux,
            architecture="free_flyer_inhouse",
            structure_delta_T_K=10.0,
        )
        assert result_loose is not None
        assert result_loose.within_limits is True

        # The entry_bondline_T_K must be the same in both cases (limit doesn't
        # affect the computation, only the within_limits check).
        assert result_tight.entry_bondline_T_K == pytest.approx(
            result_loose.entry_bondline_T_K
        )
        # And it should be in the (310, 400) split window.
        assert result_tight.entry_bondline_T_K is not None
        assert 310.0 < result_tight.entry_bondline_T_K < 400.0

    def test_entry_bondline_uses_survival_tier_when_requirement_envelope_present(self) -> None:
        peak_flux = 1.0e4
        thickness = 0.002
        k = 0.06
        tps = _build_tps_result(thickness_m=thickness)
        thermal_orbital = _build_thermal_orbital(equilibrium_T_K=290.0)

        result_legacy = payload_thermal_budget(
            thermal_orbital=thermal_orbital,
            tps_result=tps,
            payload=_build_payload(temp_min_K=260.0, temp_max_K=310.0),
            tps_k_W_mK=k,
            peak_heat_flux_W_m2=peak_flux,
            architecture="free_flyer_inhouse",
            structure_delta_T_K=10.0,
        )
        assert result_legacy is not None
        assert result_legacy.within_limits is False

        result_survival = payload_thermal_budget(
            thermal_orbital=thermal_orbital,
            tps_result=tps,
            payload=_build_payload(
                temp_min_K=260.0,
                temp_max_K=310.0,
                survival_min_K=260.0,
                survival_max_K=400.0,
            ),
            tps_k_W_mK=k,
            peak_heat_flux_W_m2=peak_flux,
            architecture="free_flyer_inhouse",
            structure_delta_T_K=10.0,
        )
        assert result_survival is not None
        assert result_survival.within_limits is True
        assert result_survival.biology_req_max_K == pytest.approx(400.0)

    # --- Fail-fast (T-24-07) ---

    def test_raises_on_zero_tps_thickness(self) -> None:
        with pytest.raises(ValueError, match="tps_thickness_m"):
            payload_thermal_budget(
                thermal_orbital=_build_thermal_orbital(),
                tps_result=_build_tps_result(thickness_m=0.0),
                payload=_build_payload(),
                tps_k_W_mK=_NOMINAL_TPS_K_W_MK,
                peak_heat_flux_W_m2=_NOMINAL_PEAK_HEAT_FLUX_W_M2,
                architecture="free_flyer_inhouse",
            )

    def test_raises_on_zero_tps_conductivity(self) -> None:
        with pytest.raises(ValueError, match="tps_k_W_mK"):
            payload_thermal_budget(
                thermal_orbital=_build_thermal_orbital(),
                tps_result=_build_tps_result(),
                payload=_build_payload(),
                tps_k_W_mK=0.0,
                peak_heat_flux_W_m2=_NOMINAL_PEAK_HEAT_FLUX_W_M2,
                architecture="free_flyer_inhouse",
            )

    def test_raises_on_zero_peak_heat_flux(self) -> None:
        with pytest.raises(ValueError, match="peak_heat_flux_W_m2"):
            payload_thermal_budget(
                thermal_orbital=_build_thermal_orbital(),
                tps_result=_build_tps_result(),
                payload=_build_payload(),
                tps_k_W_mK=_NOMINAL_TPS_K_W_MK,
                peak_heat_flux_W_m2=0.0,
                architecture="free_flyer_inhouse",
            )

    def test_raises_on_negative_tps_conductivity(self) -> None:
        with pytest.raises(ValueError, match="tps_k_W_mK"):
            payload_thermal_budget(
                thermal_orbital=_build_thermal_orbital(),
                tps_result=_build_tps_result(),
                payload=_build_payload(),
                tps_k_W_mK=-1.0,
                peak_heat_flux_W_m2=_NOMINAL_PEAK_HEAT_FLUX_W_M2,
                architecture="free_flyer_inhouse",
            )


class TestAvailableMethods:
    def test_registry_contains_payload_thermal_budget(self) -> None:
        assert "payload_thermal_budget" in AVAILABLE_METHODS
        assert callable(AVAILABLE_METHODS["payload_thermal_budget"])
