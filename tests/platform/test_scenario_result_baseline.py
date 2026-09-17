"""P0 canonical result-store baselines for current scenario selections.

Baselines are deliberately opt-in to regenerate.  Routine runs compare only and
produce a readable unified diff on behavioural drift.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from process.platform.runner import PlatformRunner
from tests.platform.baseline_environment import (
    skip_without_baseline_environment as _skip_without_baseline_environment,
)

# ── Conformance environment guard (TD-051) ────────────────────────────────────
#
# These fixtures are a *conformance* baseline, not a self-consistency check: they
# assert that this tree reproduces blessed values. That claim is only defined
# against the environment the fixtures were captured in —
# `constraints/scenario-baseline.txt` records Python 3.12.13, NumPy 1.26.4,
# SciPy 1.17.1, and CI pins Python 3.12.10.
#
# TD-051 was originally diagnosed as a macOS-versus-Linux portability defect. It
# was not. `scripts/setup.sh` preferred python3.13, so developer venvs landed
# outside the pinned series, where the entry-corridor root-find lands ~0.28% away
# (`fpa_decel_deg`) — beyond every reviewed tolerance in this file, and
# indistinguishable from a real evidence regression. All 29 checks pass on 3.12.13.
#
# So the guard fails rather than skips. "I cannot verify conformance" is a failure
# for a gate whose whole purpose is conformance; skipping would make the gate
# quietly absent, which is the fail-open pattern this repo removed elsewhere.
_FIXTURE_DIR = Path("tests/fixtures/mission_scenarios")
_VOLATILE_KEYS = {
    "created_at",
    # P6 hashes are retained in runtime evidence for provenance, but encode every
    # platform-sensitive step of a bounded numerical chain.  The portable
    # projection below retains the reviewable terminal accounting instead.
    "detailed_sample_sha256",
    "elapsed_ms",
    "execution_profile",
    "mission_path",
    "timestamp_utc",
    "total_wall_clock_s",
}
_RETIRED_IDENTITY_KEYS = {
    "selected_architecture",
}
_THERMAL_SOLVER_REL_TOLERANCE = 1.5e-3
_THERMAL_MARGIN_ABS_TOLERANCE_K = 1e-3
_RECOVERY_TARGETING_SOLVER_REL_TOLERANCE = 1e-8
_COUPLED_DISPERSION_REL_TOLERANCE = 1e-9
_OED_NATIVE_SOLVER_REL_TOLERANCE = 1e-9
_THERMAL_CASE_SOLVER_FIELDS = {
    "cold_margin_K",
    "crossing_temp_K",
    "final_mean_K",
    "heater_duty_fraction",
    "hot_margin_K",
    "margin_K",
    "sample_gradient_K",
    "sample_max_K",
    "sample_min_K",
    "time_to_limit_s",
}
_THERMAL_TOP_LEVEL_SOLVER_FIELDS = {
    "active_control_lost_hold_margin_s",
    "heater_reference_duty_fraction",
    "heater_required_W",
    "heater_required_w",
    "science_margin_K",
    "science_margin_cold_K",
    "science_margin_hot_K",
    "survival_hold_margin_s",
    "stiffness_ratio",
    "thermal_margin_K",
    "thermal_margin_cold_K",
    "thermal_margin_hot_K",
}
_POWER_SOLVER_FIELDS = {
    "average_power_W",
    "battery_capacity_Wh",
    "battery_mass_kg",
    "eclipse_W",
    "energy_Wh",
    "kit_peak_margin_W",
    "peak_W",
    "power_margin_fraction",
    "solar_array_area_m2",
    "solar_array_mass_kg",
    "survival_energy_margin_Wh",
    "survival_energy_required_Wh",
    "survival_mode_power_draw_W",
}
_POWER_MODE_SOLVER_FIELDS = {
    "heater_duty_fraction",
    "heater_w",
    "margin_w",
    "total_w",
}
_ENTRY_CORRIDOR_SOLVER_FIELDS = {
    "Q_total_J_m2",
    "corridor_width_deg",
    "entry_downrange_km",
    "fpa_decel_deg",
    "fpa_heat_flux_deg",
    "fpa_heat_load_deg",
    "fpa_shallow_deg",
    "fpa_skip_out_deg",
    "fpa_steep_deg",
    "margin_decel_deg",
    "margin_heat_flux_deg",
    "margin_heat_load_deg",
    "nominal_velocity_ms",
    "q_peak_W_m2",
}
_ENTRY_TPS_SOLVER_FIELDS = {
    "effective_thermal_thickness_m",
    "entry_duration_s",
    "estimated_tps_mass_kg",
    "peak_heat_flux_w_m2",
    "recession_depth_m",
    "recommended_thickness_m",
    "remaining_thickness_m",
    "total_heat_load_j_m2",
}
_REENTRY_DISPERSION_SOLVER_FIELDS = {
    "alongtrack_offsets_m",
    "covariance_alongtrack_crosstrack_m2",
    "covariance_m2",
    "covariance_north_east_m2",
    "east_offsets_m",
    "ellipse_azimuth_deg",
    "ellipse_major_assumption_fraction",
    "ellipse_major_sigma_m",
    "ellipse_minor_assumption_fraction",
    "ellipse_minor_sigma_m",
    "lat_offsets_m",
    "lon_offsets_m",
    "north_offsets_m",
    "peak_heating_rate_W_m2",
    "sigma_alongtrack_m",
    "sigma_crosstrack_m",
    "sigma_east_m",
    "sigma_lat_m",
    "sigma_lon_m",
    "sigma_north_m",
}
_RECOVERY_TARGETING_SOLVER_FIELDS = {
    "burn_lat_deg",
    "burn_lon_deg",
    "eip_lat_deg",
    "eip_lon_deg",
    "ellipse_major_radius_km",
    "ellipse_minor_radius_km",
    "entry_downrange_km",
}
_EXPECTED_CASUALTY_SOLVER_FIELDS = {
    "entry_downrange_km",
    "expected_casualty_ec",
    "expected_casualty_ec_p95",
    "ground_impact_velocity_ms",
    "peak_heating_rate_W_m2",
    "surviving_mass_kg",
}
_OED_ENTRY_SAMPLE_SOLVER_FIELDS = {
    "crossrange_m",
    "downrange_m",
    "end_altitude_m",
    "end_latitude_deg",
    "end_longitude_deg",
    "heat_load_j_m2",
    "initial_fpa_deg",
    "initial_speed_m_s",
    "peak_deceleration_g",
    "peak_dynamic_pressure_pa",
    "peak_heating_rate_w_m2",
}
_OED_ENTRY_CORRIDOR_COMPARISON_SOLVER_FIELDS = {
    "surface_intercept_downrange_max_m",
    "surface_intercept_downrange_min_m",
    "surface_intercept_latitude_max_deg",
    "surface_intercept_latitude_min_deg",
    "surface_intercept_longitude_max_deg",
    "surface_intercept_longitude_min_deg",
}
_OED_DESCENT_SAMPLE_SOLVER_FIELDS = {
    "deployment_altitude_m",
    "deployment_dynamic_pressure_pa",
    "deployment_latitude_deg",
    "deployment_longitude_deg",
    "deployment_mach",
    "deployment_time_s",
    "deployment_vertical_rate_m_s",
    "touchdown_latitude_deg",
    "touchdown_longitude_deg",
    "touchdown_speed_m_s",
    "touchdown_time_s",
    "wind_drift_east_m",
    "wind_drift_north_m",
}
_TRAJECTORY_GRID_POINTS = 25
_SOLVER_WARNING_DURATION = re.compile(r"(powered safe-mode survival hold is short by )\d+( s \(case X2_SAFE_HOLD\))")


@dataclass(frozen=True)
class BaselineCase:
    """One reviewed scenario/fidelity value baseline."""

    fixture_slug: str
    scenario_slug: str
    scenario_configuration: str
    thermal_fidelity: str | None = None
    expected_provider_kind: str | None = None

    def selection(self) -> dict[str, str | None]:
        selection: dict[str, str | None] = {
            "scenario_slug": self.scenario_slug,
            "scenario_configuration": self.scenario_configuration,
        }
        if self.thermal_fidelity is not None:
            selection["thermal_fidelity"] = self.thermal_fidelity
        return selection


_BASELINE_CASES = (
    BaselineCase("hosted_cubelab_iod", "hosted_reentry", "data_only"),
    BaselineCase("stage_ride", "upper_stage_entry_demo", "nominal"),
    BaselineCase("free_flyer_tug", "bus_capsule_return", "mira"),
    BaselineCase("free_flyer_bus", "bus_capsule_return", "pioneer"),
    BaselineCase(
        "bus_capsule_pioneer",
        "bus_capsule_return",
        "pioneer",
    ),
    BaselineCase(
        "integrated_return_replaceable_tps",
        "integrated_return_vehicle",
        "replaceable_tps",
    ),
    BaselineCase(
        "integrated_return_reusable_tps",
        "integrated_return_vehicle",
        "reusable_tps",
    ),
    BaselineCase(
        "free_flyer_inhouse",
        "integrated_return_vehicle",
        "replaceable_tps",
    ),
    BaselineCase(
        "hosted_cubelab_iod_analytic_orbital_flux",
        "hosted_reentry",
        "data_only",
        thermal_fidelity="analytic_orbital_flux",
        expected_provider_kind="host_regulated",
    ),
    BaselineCase(
        "free_flyer_inhouse_analytic_orbital_flux",
        "integrated_return_vehicle",
        "replaceable_tps",
        thermal_fidelity="analytic_orbital_flux",
        expected_provider_kind="free_surface_flux",
    ),
)


def _fixture_path(case: BaselineCase) -> Path:
    return _FIXTURE_DIR / f"platform_result_{case.fixture_slug}.json"


def _canonical_payload(case: BaselineCase) -> dict[str, Any]:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        case.selection(),
    )
    payload = store.payload().model_dump(mode="json")
    payload = _remove_volatile_metadata(payload)
    payload["results"] = sorted(payload["results"], key=lambda row: row["id"])
    return payload


def _remove_volatile_metadata(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _remove_volatile_metadata(item)
            for key, item in value.items()
            if key not in _VOLATILE_KEYS | _RETIRED_IDENTITY_KEYS
        }
    if isinstance(value, list):
        return [_remove_volatile_metadata(item) for item in value]
    return value


def _regenerate_baselines(cases: tuple[BaselineCase, ...] = _BASELINE_CASES) -> None:
    """Capture reviewed P0 baselines; never invoked by a normal test run.

    Run the documented one-shot helper from the repository root before approving a
    baseline update.
    """
    _FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for case in cases:
        path = _fixture_path(case)
        path.write_text(
            json.dumps(_portable_solver_projection(_canonical_payload(case)), indent=2, sort_keys=True)
        )
        print(f"wrote {path}")


def _snapshot_diff(expected: dict[str, Any], actual: dict[str, Any]) -> str:
    mismatches: list[str] = []
    _compare_values(
        _portable_solver_projection(expected),
        _portable_solver_projection(actual),
        path="$",
        mismatches=mismatches,
        result_id=None,
    )
    return "\n".join(mismatches)


def _portable_solver_projection(value: Any) -> Any:
    """Project adaptive solver traces into portable comparison evidence.

    Raw adaptive samples remain in runtime result-store/API evidence. Their accepted
    step sequence is solver-platform dependent, so the fixture projection replaces
    thermal time/temperature arrays with a portable 25-point interpolation and
    native entry trace arrays with topology only. P6 sample arrays are likewise
    reduced to exhaustive terminal accounting; their raw numerical chains and
    associated provenance hashes remain in runtime evidence but are not portable
    fixture evidence. Discrete design-driver fields and scalar decision outputs
    remain compared.
    """
    if isinstance(value, str):
        return _SOLVER_WARNING_DURATION.sub(r"\1<solver-derived>\2", value)
    if isinstance(value, list):
        return [_portable_solver_projection(item) for item in value]
    if not isinstance(value, dict):
        return value
    projected = {key: _portable_solver_projection(item) for key, item in value.items()}
    times = value.get("transient_t_h")
    samples = value.get("transient_sample_c")
    if _is_trajectory(times, samples):
        projected.pop("transient_t_h")
        projected.pop("transient_sample_c")
        projected["transient_portable_samples_c"] = _resample_trajectory(times, samples)
    sizing_trajectories = value.get("sizing_trajectories")
    if isinstance(sizing_trajectories, dict):
        projected["sizing_trajectories"] = _trajectory_shape(sizing_trajectories)
    trace = value.get("trace")
    if _is_native_entry_trace(trace):
        projected["trace"] = _native_entry_trace_shape(trace)
    opportunities = value.get("opportunities")
    if _is_opportunity_population(opportunities):
        projected["opportunities"] = _opportunity_population_ledger(opportunities)
    samples = value.get("samples")
    if _is_coupled_dispersion_samples(samples):
        projected["samples"] = _coupled_dispersion_sample_ledger(samples)
    if _is_native_oed_record(value):
        values = projected.get("values")
        if isinstance(values, dict) and _is_coupled_dispersion_record(value):
            values.pop("detailed_sample_sha256", None)
        provenance = projected.get("provenance")
        if isinstance(provenance, dict):
            # These lineage fingerprints encode upstream burn/entry/descent
            # requests. Those requests contain solver-derived states, so their
            # hashes are necessarily platform-sensitive.
            provenance.pop("input_sha256", None)
            provenance.pop("detailed_sample_sha256", None)
    return projected


def _is_native_entry_trace(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) >= 2
        and all(isinstance(point, dict) for point in value)
        and all("time_s" in point for point in value)
    )


def _is_native_oed_record(value: dict[str, Any]) -> bool:
    """Return whether a record carries a solver-derived OED request hash."""
    result_id = value.get("id")
    return isinstance(result_id, str) and (
        result_id.startswith("mission.coupled_dispersion.")
        or result_id.startswith("mission.entry_interface.")
        or result_id.startswith("mission.entry_descent.")
        or result_id.startswith("safety.landing_containment.")
    )


def _native_entry_trace_shape(trace: list[dict[str, Any]]) -> dict[str, Any]:
    """Keep portable native-entry trace topology without adaptive step arrays."""
    fields = [set(point) for point in trace]
    return {
        "fields": sorted(set().union(*fields)),
        "aligned_fields": len({frozenset(field_set) for field_set in fields}) == 1,
    }


def _is_opportunity_population(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) > 0
        and all(isinstance(opportunity, dict) and "status" in opportunity for opportunity in value)
    )


def _opportunity_population_ledger(
    opportunities: list[dict[str, Any]],
) -> dict[str, Any]:
    """Retain P2/P3 population identity and terminal accounting without raw states."""
    return {
        "count": len(opportunities),
        "status_counts": dict(sorted(Counter(str(item["status"]) for item in opportunities).items())),
        "rejection_reason_counts": dict(
            sorted(Counter(str(item.get("rejection_reason")) for item in opportunities).items())
        ),
        "injection_case_ids": sorted(
            {str(item["injection_case_id"]) for item in opportunities if "injection_case_id" in item}
        ),
        "execution_case_ids": sorted(
            {str(item["execution_case_id"]) for item in opportunities if "execution_case_id" in item}
        ),
    }


def _is_coupled_dispersion_record(value: dict[str, Any]) -> bool:
    result_id = value.get("id")
    return isinstance(result_id, str) and result_id.startswith("mission.coupled_dispersion.")


def _is_coupled_dispersion_samples(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) > 0
        and all(isinstance(sample, dict) and "terminal_outcome" in sample for sample in value)
    )


def _coupled_dispersion_sample_ledger(samples: list[dict[str, Any]]) -> dict[str, Any]:
    """Retain every P6 terminal class without pinning platform-sensitive samples."""
    return {
        "count": len(samples),
        "terminal_outcome_counts": dict(
            sorted(Counter(str(sample["terminal_outcome"]) for sample in samples).items())
        ),
    }


def _trajectory_shape(value: Any) -> Any:
    """Preserve entry-trace topology while excluding adaptive sample count/value drift."""
    if isinstance(value, dict):
        numeric_series = {
            key: item
            for key, item in value.items()
            if isinstance(item, list) and all(isinstance(sample, (int, float)) for sample in item)
        }
        if numeric_series and len(numeric_series) == len(value):
            sample_counts = {len(series) for series in numeric_series.values()}
            return {
                "series": sorted(numeric_series),
                "aligned_samples": len(sample_counts) == 1,
            }
        return {key: _trajectory_shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_trajectory_shape(item) for item in value]
    return value


def _is_trajectory(times: Any, samples: Any) -> bool:
    return (
        isinstance(times, list)
        and isinstance(samples, list)
        and len(times) == len(samples)
        and len(times) >= 2
        and all(isinstance(item, (int, float)) and math.isfinite(item) for item in [*times, *samples])
        and all(float(right) > float(left) for left, right in zip(times, times[1:]))
    )


def _resample_trajectory(times: list[float], samples: list[float]) -> list[float]:
    end = float(times[-1])
    assert end > 0.0
    grid = [end * index / (_TRAJECTORY_GRID_POINTS - 1) for index in range(_TRAJECTORY_GRID_POINTS)]
    result: list[float] = []
    source_index = 0
    for target in grid:
        while source_index < len(times) - 2 and float(times[source_index + 1]) < target:
            source_index += 1
        left_t, right_t = float(times[source_index]), float(times[source_index + 1])
        left_y, right_y = float(samples[source_index]), float(samples[source_index + 1])
        fraction = (target - left_t) / (right_t - left_t)
        result.append(left_y + fraction * (right_y - left_y))
    return result


def _compare_values(
    expected: Any,
    actual: Any,
    *,
    path: str,
    mismatches: list[str],
    result_id: str | None,
) -> None:
    if path == "$.run_metadata.available_scenarios" and _is_reviewed_p45_discovery(expected, actual):
        return
    if isinstance(expected, float) and isinstance(actual, float):
        if _solver_values_close(expected, actual, path=path, result_id=result_id):
            return
        if expected != actual:
            mismatches.append(f"{path}: expected {expected!r}, got {actual!r}")
        return
    if isinstance(expected, dict) and isinstance(actual, dict):
        child_result_id = _result_id_from_record(expected, result_id)
        expected_keys = set(expected)
        actual_keys = set(actual)
        if expected_keys != actual_keys:
            mismatches.append(f"{path}: keys differ; expected={sorted(expected_keys)}, got={sorted(actual_keys)}")
        for key in sorted(expected_keys & actual_keys):
            _compare_values(
                expected[key],
                actual[key],
                path=f"{path}.{key}",
                mismatches=mismatches,
                result_id=child_result_id,
            )
        return
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            mismatches.append(f"{path}: length differs; expected={len(expected)}, got={len(actual)}")
        for index, (expected_item, actual_item) in enumerate(zip(expected, actual)):
            _compare_values(
                expected_item,
                actual_item,
                path=f"{path}[{index}]",
                mismatches=mismatches,
                result_id=result_id,
            )
        return
    if expected != actual:
        mismatches.append(f"{path}: expected {expected!r}, got {actual!r}")


def _is_reviewed_p45_discovery(expected: Any, actual: Any) -> bool:
    """Allow only declared non-default scenario identities to extend inventories."""
    if not isinstance(expected, list) or not isinstance(actual, list):
        return False

    def keys(values: list[Any]) -> set[tuple[str, str]] | None:
        resolved: set[tuple[str, str]] = set()
        for value in values:
            if not isinstance(value, dict):
                return None
            slug, configuration = value.get("slug"), value.get("configuration")
            if not isinstance(slug, str) or not isinstance(configuration, str):
                return None
            resolved.add((slug, configuration))
        return resolved

    expected_keys, actual_keys = keys(expected), keys(actual)
    return (
        expected_keys is not None
        and actual_keys is not None
        and expected_keys <= actual_keys
        and actual_keys - expected_keys
        <= {
            ("integrated_return_vehicle", "reusable_tps"),
            ("hosted_reentry", "controlled_land_recovery"),
            ("hosted_reentry", "controlled_recovery_koonibba_synthetic"),
            ("hosted_reentry", "controlled_recovery_azores_synthetic"),
            ("hosted_reentry", "controlled_recovery_koonibba_targeting_synthetic"),
            ("hosted_reentry", "controlled_recovery_azores_targeting_synthetic"),
        }
    )


def _solver_values_close(
    expected: float,
    actual: float,
    *,
    path: str,
    result_id: str | None,
) -> bool:
    """Compare only reviewed solver values without masking zeros or sign changes."""
    if not _is_solver_derived_path(path, result_id):
        return False
    if expected == 0.0 or actual == 0.0 or (expected < 0.0) != (actual < 0.0):
        return False
    abs_tolerance = _THERMAL_MARGIN_ABS_TOLERANCE_K if _is_thermal_case_margin_path(path, result_id) else 0.0
    relative_tolerance = (
        _RECOVERY_TARGETING_SOLVER_REL_TOLERANCE
        if result_id == "mission.recovery_targeting"
        else (
            _COUPLED_DISPERSION_REL_TOLERANCE
            if result_id is not None and result_id.startswith("mission.coupled_dispersion.")
            else (
                _OED_NATIVE_SOLVER_REL_TOLERANCE
                if _is_native_oed_result_id(result_id)
                else _THERMAL_SOLVER_REL_TOLERANCE
            )
        )
    )
    return math.isclose(
        expected,
        actual,
        rel_tol=relative_tolerance,
        abs_tol=abs_tolerance,
    )


def _is_thermal_case_margin_path(path: str, result_id: str | None) -> bool:
    """The reviewed physical floor applies only to transient case temperature margins."""
    if result_id != "system.payload_thermal_control":
        return False
    values_path = path.partition(".values.")[2]
    if not values_path.startswith("thermal_cases["):
        return False
    field = values_path.split("].", 1)[1].split("[", 1)[0]
    return field in {"cold_margin_K", "hot_margin_K", "margin_K"}


def _result_id_from_record(expected: dict[str, Any], inherited: str | None) -> str | None:
    value = expected.get("id")
    return value if isinstance(value, str) and "module_id" in expected else inherited


def _is_solver_derived_path(path: str, result_id: str | None) -> bool:
    """Return whether a value is traced to a reviewed numerical solver.

    The numerical allowance is deliberately narrow: no static input, geometry,
    catalogue value, source, verdict, or threshold is included. The listed power
    fields are direct heater-duty propagation from the thermal solver. A zero-valued
    value and every sign change remain exact; only nonzero same-sign thermal-case
    margins have a separately reviewed physical absolute floor.
    """
    values_path = path.partition(".values.")[2]
    if not values_path:
        return False
    if result_id == "system.payload_thermal_control":
        if values_path.startswith("thermal_cases["):
            field = values_path.split("].", 1)[1].split("[", 1)[0]
            return field in _THERMAL_CASE_SOLVER_FIELDS or field in {
                "transient_sample_c",
                "transient_t_h",
                "transient_portable_samples_c",
            }
        if values_path.startswith("heater_per_case_duty["):
            return values_path.endswith(".heater_duty_fraction")
        if values_path.split(".", 1)[0] in _THERMAL_TOP_LEVEL_SOLVER_FIELDS:
            return True
        return (
            values_path.startswith("conductance_sweep_inputs.nominal_")
            or values_path.startswith("sun_pointing_whatif.case_summaries[")
            or values_path.startswith("sun_pointing_whatif.delta.")
            or values_path.startswith("sun_pointing_whatif.nadir.")
            or values_path.startswith("sun_pointing_whatif.sun_pointing.")
        )
    if result_id == "system.power_budget":
        if values_path.startswith("power_modes["):
            field = values_path.split("].", 1)[1].split("[", 1)[0]
            return field in _POWER_MODE_SOLVER_FIELDS
        return values_path in _POWER_SOLVER_FIELDS
    if result_id == "mission.entry_corridor":
        return values_path.split("[", 1)[0] in _ENTRY_CORRIDOR_SOLVER_FIELDS
    if result_id == "mission.entry_tps":
        top_level = values_path.split(".", 1)[0].split("[", 1)[0]
        return top_level in _ENTRY_TPS_SOLVER_FIELDS or values_path.startswith("candidate_rows[")
    if result_id == "mission.orbital_lifetime":
        return values_path in {"lifetime_solar_max_yr", "lifetime_solar_min_yr"}
    if result_id == "regulatory.debris_lifetime":
        return values_path in {"lifetime_solar_min_yr", "margin_yr"}
    if result_id == "safety.expected_casualty_ec":
        return values_path.split("[", 1)[0] in _EXPECTED_CASUALTY_SOLVER_FIELDS
    if result_id == "safety.reentry_dispersion":
        return values_path.split("[", 1)[0] in _REENTRY_DISPERSION_SOLVER_FIELDS
    if result_id == "mission.recovery_targeting":
        return values_path.split("[", 1)[0] in _RECOVERY_TARGETING_SOLVER_FIELDS
    if _is_native_oed_result_id(result_id):
        if result_id.startswith("mission.entry_interface."):
            return values_path.startswith("eip_states[") and ".eip_state." in values_path
        if result_id.startswith("mission.entry_descent."):
            if values_path.startswith("samples["):
                return _sample_field(values_path) in _OED_ENTRY_SAMPLE_SOLVER_FIELDS
            return (
                values_path.startswith("eip_corridor_intercept_comparison.")
                and values_path.rsplit(".", 1)[-1] in _OED_ENTRY_CORRIDOR_COMPARISON_SOLVER_FIELDS
            )
        if result_id.startswith("safety.landing_containment.") and values_path.startswith("samples["):
            return _sample_field(values_path) in _OED_DESCENT_SAMPLE_SOLVER_FIELDS
    if result_id is not None and result_id.startswith("mission.coupled_dispersion."):
        return values_path.startswith("error_budget[") and values_path.endswith(".variance_fraction")
    return False


def _is_native_oed_result_id(result_id: str | None) -> bool:
    return result_id is not None and (
        result_id.startswith("mission.entry_interface.")
        or result_id.startswith("mission.entry_descent.")
        or result_id.startswith("safety.landing_containment.")
    )


def _sample_field(values_path: str) -> str:
    """Return the direct sample field from a result-store values path."""
    return values_path.split("].", 1)[1].split("[", 1)[0]


@pytest.mark.slow
@pytest.mark.snapshot
@pytest.mark.parametrize("case", _BASELINE_CASES, ids=lambda case: case.fixture_slug)
def test_platform_result_matches_p0_baseline(case: BaselineCase) -> None:
    _skip_without_baseline_environment()
    path = _fixture_path(case)
    if not path.is_file():
        pytest.skip(f"P0 baseline not captured: {path}. Run _regenerate_baselines() and review the fixture.")
    expected = json.loads(path.read_text())
    actual = _canonical_payload(case)
    diff = _snapshot_diff(expected, actual)
    if diff:
        pytest.fail(f"P0 scenario baseline drift for {case.fixture_slug}:\n{diff}")
    if case.expected_provider_kind is not None:
        thermal = next(record for record in actual["results"] if record["id"] == "system.payload_thermal_control")
        assert case.expected_provider_kind in thermal["values"]["provider_kinds"]


def test_canonical_payload_retains_coverage_and_removes_only_volatile_metadata() -> None:
    payload = _canonical_payload(_BASELINE_CASES[0])
    metadata = payload["run_metadata"]
    assert "created_at" not in metadata
    assert "execution_profile" not in metadata
    assert "selected_architecture" not in metadata
    assert metadata["analysis_coverage"]["status"] == "complete"
    assert payload["results"]


def test_snapshot_diff_detects_unwhitelisted_small_value_mutation() -> None:
    expected = {"values": {"host_optics": {"radiator_area_m2": 0.06}}}
    actual = {"values": {"host_optics": {"radiator_area_m2": 0.0600001}}}

    diff = _snapshot_diff(expected, actual)

    assert "radiator_area_m2" in diff


def test_snapshot_diff_rejects_dimensioned_bus_capsule_handover_mutation() -> None:
    expected = {
        "results": [
            {
                "id": "scenario.bus_capsule_return.dimensioned_separation",
                "values": {
                    "bus_mass_kg": 300.0,
                    "capsule_mass_kg": 120.0,
                    "pre_separation_mass_kg": 420.0,
                    "post_separation_mass_kg": 420.0,
                },
            }
        ]
    }
    mutated = json.loads(json.dumps(expected))
    mutated["results"][0]["values"]["post_separation_mass_kg"] = 419.0

    assert "post_separation_mass_kg" in _snapshot_diff(expected, mutated)


def test_snapshot_diff_rejects_unreviewed_scenario_discovery() -> None:
    expected = {
        "run_metadata": {
            "available_scenarios": [
                {
                    "slug": "integrated_return_vehicle",
                    "configuration": "replaceable_tps",
                }
            ]
        }
    }
    mutated = json.loads(json.dumps(expected))
    mutated["run_metadata"]["available_scenarios"].append(
        {"slug": "unreviewed_scenario", "configuration": "unexpected"}
    )

    assert "available_scenarios" in _snapshot_diff(expected, mutated)


def test_snapshot_diff_bounds_thermal_transient_tolerance() -> None:
    expected = {
        "results": [
            {
                "id": "system.payload_thermal_control",
                "module_id": "system.payload_thermal_control.low",
                "values": {"thermal_cases": [{"transient_sample_c": [1.0]}]},
            }
        ]
    }

    ignored = _snapshot_diff(
        expected,
        {
            "results": [
                {
                    "id": "system.payload_thermal_control",
                    "module_id": "system.payload_thermal_control.low",
                    "values": {"thermal_cases": [{"transient_sample_c": [1.001]}]},
                }
            ]
        },
    )
    rejected = _snapshot_diff(
        expected,
        {
            "results": [
                {
                    "id": "system.payload_thermal_control",
                    "module_id": "system.payload_thermal_control.low",
                    "values": {"thermal_cases": [{"transient_sample_c": [1.002]}]},
                }
            ]
        },
    )

    assert ignored == ""
    assert "transient_sample_c" in rejected


def test_snapshot_diff_keeps_zero_valued_transient_samples_exact() -> None:
    expected = {
        "results": [
            {
                "id": "system.payload_thermal_control",
                "module_id": "system.payload_thermal_control.low",
                "values": {"thermal_cases": [{"transient_t_h": [0.0]}]},
            }
        ]
    }
    actual = {
        "results": [
            {
                "id": "system.payload_thermal_control",
                "module_id": "system.payload_thermal_control.low",
                "values": {"thermal_cases": [{"transient_t_h": [0.000001]}]},
            }
        ]
    }

    assert "transient_t_h" in _snapshot_diff(expected, actual)


def test_snapshot_diff_compares_adaptive_trajectories_on_the_portable_grid() -> None:
    expected = {"transient_t_h": [0.0, 1.0], "transient_sample_c": [0.0, 10.0]}
    equivalent = {
        "transient_t_h": [0.0, 0.25, 0.5, 0.75, 1.0],
        "transient_sample_c": [0.0, 2.5, 5.0, 7.5, 10.0],
    }
    drifted = {
        "transient_t_h": [0.0, 0.25, 0.5, 0.75, 1.0],
        "transient_sample_c": [0.0, 2.5, 5.2, 7.5, 10.0],
    }

    assert _snapshot_diff(expected, equivalent) == ""
    assert "transient_portable_samples_c" in _snapshot_diff(expected, drifted)


def test_snapshot_diff_tolerates_realistic_portable_grid_solver_jitter() -> None:
    def payload(times: list[float], samples: list[float]) -> dict[str, Any]:
        return {
            "results": [
                {
                    "id": "system.payload_thermal_control",
                    "module_id": "system.payload_thermal_control.low",
                    "values": {"thermal_cases": [{"transient_t_h": times, "transient_sample_c": samples}]},
                }
            ]
        }

    expected = payload([0.0, 0.5, 1.0], [300.0, 304.0, 310.0])
    within_tolerance = payload([0.0, 0.2, 0.5, 0.8, 1.0], [300.2, 301.8, 304.2, 307.8, 310.2])
    beyond_tolerance = payload([0.0, 0.2, 0.5, 0.8, 1.0], [300.6, 302.2, 304.6, 308.2, 310.6])

    assert _snapshot_diff(expected, within_tolerance) == ""
    assert "transient_portable_samples_c" in _snapshot_diff(expected, beyond_tolerance)


def test_snapshot_diff_keeps_entry_trace_shape_but_not_platform_sensitive_samples() -> None:
    def payload(altitude: list[float], *, include_time: bool = True) -> dict[str, Any]:
        trajectory = {"altitude_km": altitude}
        if include_time:
            trajectory["time_s"] = list(range(len(altitude)))
        return {
            "results": [
                {
                    "id": "mission.entry_corridor",
                    "module_id": "mission.entry_corridor.low",
                    "values": {
                        "q_peak_W_m2": 2_500_000.0,
                        "sizing_trajectories": {"nominal": trajectory},
                    },
                }
            ]
        }

    expected = payload([120.0, 70.0, 10.0])
    same_shape = payload([120.0, 71.0, 9.0, 4.0])
    changed_shape = payload([120.0, 70.0, 10.0], include_time=False)

    assert _snapshot_diff(expected, same_shape) == ""
    assert ".series" in _snapshot_diff(expected, changed_shape)


def test_snapshot_diff_compacts_native_entry_trace_to_topology() -> None:
    expected = {
        "trace": [
            {"time_s": 0.0, "altitude_m": 120_000.0},
            {"time_s": 1.0, "altitude_m": 119_000.0},
        ]
    }
    equivalent = {
        "trace": [
            {"time_s": 0.0, "altitude_m": 120_500.0},
            {"time_s": 0.5, "altitude_m": 119_750.0},
            {"time_s": 1.0, "altitude_m": 119_000.0},
        ]
    }
    drifted = {
        "trace": [
            {"time_s": 0.0, "altitude_m": 120_000.0},
            {"time_s": 1.0, "altitude_m": 119_000.0, "speed_m_s": 7_900.0},
        ]
    }

    assert _snapshot_diff(expected, equivalent) == ""
    assert "trace" in _snapshot_diff(expected, drifted)


def test_snapshot_diff_compacts_opportunity_population_to_terminal_ledger() -> None:
    expected = {
        "opportunities": [
            {"status": "reachable", "rejection_reason": None, "lineage_id": "one"},
            {"status": "rejected", "rejection_reason": "outside_corridor", "lineage_id": "two"},
        ]
    }
    equivalent = {
        "opportunities": [
            {"status": "reachable", "rejection_reason": None, "lineage_id": "changed"},
            {"status": "rejected", "rejection_reason": "outside_corridor", "lineage_id": "also-changed"},
        ]
    }
    drifted = {
        "opportunities": [
            {"status": "rejected", "rejection_reason": "outside_corridor"},
            {"status": "rejected", "rejection_reason": "outside_corridor"},
        ]
    }

    assert _snapshot_diff(expected, equivalent) == ""
    assert "status_counts" in _snapshot_diff(expected, drifted)


def test_snapshot_diff_compacts_p6_samples_and_volatile_lineage_hashes() -> None:
    def payload(*, terminal_outcomes: list[str], variance_fraction: float, input_hash: str) -> dict[str, Any]:
        return {
            "results": [
                {
                    "id": "mission.coupled_dispersion.return_body",
                    "module_id": "mission.oed_coupled_dispersion.screening",
                    "values": {
                        "detailed_sample_sha256": "a" * 64,
                        "samples": [
                            {
                                "sample_id": index,
                                "terminal_outcome": outcome,
                                "touchdown_latitude_deg": -30.0 + index,
                            }
                            for index, outcome in enumerate(terminal_outcomes)
                        ],
                        "error_budget": [
                            {
                                "group": "Residual and interactions",
                                "variance_fraction": variance_fraction,
                            }
                        ],
                    },
                    "provenance": {
                        "detailed_sample_sha256": "b" * 64,
                        "input_sha256": input_hash,
                    },
                }
            ]
        }

    expected = payload(
        terminal_outcomes=["recovery_geometry_open", "recovery_geometry_open"],
        variance_fraction=0.5,
        input_hash="c" * 64,
    )
    platform_jitter = payload(
        terminal_outcomes=["recovery_geometry_open", "recovery_geometry_open"],
        variance_fraction=0.5000000001,
        input_hash="d" * 64,
    )
    platform_jitter["results"][0]["values"]["detailed_sample_sha256"] = "e" * 64
    platform_jitter["results"][0]["provenance"]["detailed_sample_sha256"] = "f" * 64
    terminal_drift = payload(
        terminal_outcomes=["recovery_geometry_open", "solver_failure"],
        variance_fraction=0.5,
        input_hash="d" * 64,
    )
    budget_drift = payload(
        terminal_outcomes=["recovery_geometry_open", "recovery_geometry_open"],
        variance_fraction=0.50001,
        input_hash="d" * 64,
    )

    assert _snapshot_diff(expected, platform_jitter) == ""
    assert "terminal_outcome_counts" in _snapshot_diff(expected, terminal_drift)
    assert "variance_fraction" in _snapshot_diff(expected, budget_drift)


def test_snapshot_diff_tolerates_only_native_oed_solver_fields() -> None:
    def payload(*, scale: float, input_hash: str) -> dict[str, Any]:
        return {
            "results": [
                {
                    "id": "mission.entry_interface.return_body",
                    "module_id": "mission.oed_entry_interface.screening",
                    "values": {"eip_states": [{"eip_state": {"position_m": [6_500_000.0 * scale]}}]},
                    "provenance": {"input_sha256": input_hash},
                },
                {
                    "id": "mission.entry_descent.return_body",
                    "module_id": "mission.oed_geographic_entry.screening",
                    "values": {
                        "samples": [
                            {
                                "end_altitude_m": 0.0,
                                "downrange_m": 2_000_000.0 * scale,
                                "peak_heating_rate_w_m2": 1_000_000.0 * scale,
                            }
                        ],
                        "eip_corridor_intercept_comparison": {
                            "eip_corridor": {"central_longitude_deg": 132.0},
                            "surface_intercept_downrange_max_m": 2_100_000.0 * scale,
                        },
                    },
                    "provenance": {"input_sha256": input_hash},
                },
                {
                    "id": "safety.landing_containment.return_body",
                    "module_id": "safety.oed_parachute_descent.screening",
                    "values": {
                        "samples": [
                            {
                                "deployment_altitude_m": 3_000.0 * scale,
                                "deployment_time_s": 520.0 * scale,
                                "deployment_vertical_rate_m_s": 45.0 * scale,
                                "touchdown_speed_m_s": 4.6 * scale,
                                "wind_drift_north_m": 21.0 * scale,
                            }
                        ]
                    },
                    "provenance": {"input_sha256": input_hash},
                },
            ]
        }

    expected = payload(scale=1.0, input_hash="a" * 64)
    platform_jitter = payload(scale=1.0 + 1e-10, input_hash="b" * 64)
    assert _snapshot_diff(expected, platform_jitter) == ""

    non_solver_mutation = payload(scale=1.0, input_hash="b" * 64)
    non_solver_mutation["results"][1]["values"]["eip_corridor_intercept_comparison"]["eip_corridor"][
        "central_longitude_deg"
    ] = 132.000001
    assert "central_longitude_deg" in _snapshot_diff(expected, non_solver_mutation)

    zero_residual = payload(scale=1.0, input_hash="b" * 64)
    zero_residual["results"][1]["values"]["samples"][0]["end_altitude_m"] = -(2**-30)
    assert "end_altitude_m" in _snapshot_diff(expected, zero_residual)


def test_snapshot_diff_tolerates_only_entry_solver_fields() -> None:
    expected = {
        "results": [
            {
                "id": "mission.entry_corridor",
                "module_id": "mission.entry_corridor.low",
                "values": {"q_peak_W_m2": 2_500_000.0, "dispersion_velocity_sigma_ms": 180.0},
            }
        ]
    }
    tolerated = {
        "results": [
            {
                "id": "mission.entry_corridor",
                "module_id": "mission.entry_corridor.low",
                "values": {"q_peak_W_m2": 2_500_100.0, "dispersion_velocity_sigma_ms": 180.0},
            }
        ]
    }
    static_mutation = {
        "results": [
            {
                "id": "mission.entry_corridor",
                "module_id": "mission.entry_corridor.low",
                "values": {"q_peak_W_m2": 2_500_000.0, "dispersion_velocity_sigma_ms": 180.1},
            }
        ]
    }

    assert _snapshot_diff(expected, tolerated) == ""
    assert "dispersion_velocity_sigma_ms" in _snapshot_diff(expected, static_mutation)


def test_snapshot_diff_bounds_recovery_targeting_solver_portability() -> None:
    def payload(
        ellipse_major_radius_km: float,
        *,
        target_radius_km: float = 400.0,
    ) -> dict[str, Any]:
        return {
            "results": [
                {
                    "id": "mission.recovery_targeting",
                    "module_id": "mission.recovery_targeting.low",
                    "values": {
                        "ellipse_major_radius_km": ellipse_major_radius_km,
                        "target_radius_km": target_radius_km,
                    },
                }
            ]
        }

    expected = payload(388.4278788350212)

    assert _snapshot_diff(expected, payload(388.427881)) == ""
    assert "ellipse_major_radius_km" in _snapshot_diff(expected, payload(388.42789))
    assert "target_radius_km" in _snapshot_diff(
        expected,
        payload(388.4278788350212, target_radius_km=400.000001),
    )
    assert "ellipse_major_radius_km" in _snapshot_diff(expected, payload(0.0))
    assert "ellipse_major_radius_km" in _snapshot_diff(expected, payload(-388.4278788350212))


def test_snapshot_diff_rejects_near_zero_thermal_margin_sign_flip() -> None:
    expected = {
        "results": [
            {
                "id": "system.payload_thermal_control",
                "module_id": "system.payload_thermal_control.low",
                "values": {"thermal_margin_K": 0.000001},
            }
        ]
    }
    actual = {
        "results": [
            {
                "id": "system.payload_thermal_control",
                "module_id": "system.payload_thermal_control.low",
                "values": {"thermal_margin_K": -0.000001},
            }
        ]
    }

    assert "thermal_margin_K" in _snapshot_diff(expected, actual)


def test_snapshot_diff_bounds_thermal_case_margin_absolute_floor() -> None:
    def payload(margin: float) -> dict[str, Any]:
        return {
            "results": [
                {
                    "id": "system.payload_thermal_control",
                    "module_id": "system.payload_thermal_control.low",
                    "values": {"thermal_cases": [{"cold_margin_K": margin}]},
                }
            ]
        }

    expected = payload(0.13)

    assert _snapshot_diff(expected, payload(0.1308)) == ""
    assert "cold_margin_K" in _snapshot_diff(expected, payload(0.1311))
    assert "cold_margin_K" in _snapshot_diff(expected, payload(-0.0002))
