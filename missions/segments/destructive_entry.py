"""DestructiveEntry segment — uncontrolled ballistic re-entry (Hosted_IOD / NaturalDecay).

Calls analyses/astrodynamics/destructive_entry.py to compute the full entry
trajectory, aerothermal environment, ablation budget, and NASA-STD-8719.14 Ec.
Writes results to the segment Data dict so process/export.py can surface them
in whiteboard_export.json under architecture_budgets[concept]["entry_analysis"].

Instrumented TPS stretch objective: if `tps_instrumented=True` is set in the
vehicle YAML block, also calls analyses/structures/tps_response.py to compute
1D transient temperature profiles at embedded sensor depths.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from core.data import Data
from core.state import MissionState
from missions.segments.base import MissionSegment

if TYPE_CHECKING:
    from analyses.base import AnalysisSet
    from core.vehicle import Vehicle

log = logging.getLogger(__name__)


def _get_float(obj: Any, *keys: str, default: float = 0.0) -> float:
    """Safely retrieve a float attribute from an object or nested dict."""
    for k in keys:
        try:
            if hasattr(obj, k):
                val = getattr(obj, k)
            elif hasattr(obj, "get"):
                val = obj.get(k)
            else:
                return default
            if val is not None:
                return float(val)
        except (TypeError, ValueError, AttributeError):
            pass
    return default


class DestructiveEntry(MissionSegment):
    """Destructive re-entry segment (Hosted_IOD and NaturalDecay architectures).

    Evaluates:
      1. 3-DoF ballistic trajectory (integrate_3dof) from EIP at 120 km
      2. Peak aerothermal environment (Sutton-Graves stagnation heating)
      3. Ablation mass fraction + surviving debris mass
      4. Terminal (ground-impact) velocity
      5. NASA-STD-8719.14A expected casualty Ec
      6. (stretch) 1D transient TPS in-depth temperature response if tps_instrumented=True
    """

    tag: str = "destructive_entry"

    @property
    def recovers_samples(self) -> bool:
        return False

    def evaluate(
        self,
        vehicle: "Vehicle",
        state: MissionState,
        analyses: "AnalysisSet",  # noqa: ARG002
        registry: Any,            # noqa: ARG002
    ) -> tuple[Data, MissionState]:
        # P39B (2026-06-14): consolidated through the analyses.fast_path
        # facade (D1=b authorization). The function body is unchanged —
        # fast_path re-exports the same compute_destructive_entry from
        # analyses.astrodynamics.destructive_entry. Routing through the
        # facade aligns the missions-segment layer with the same import
        # convention used by all app/* consumers, without introducing
        # a missions → app layering inversion.
        from analyses.fast_path import compute_destructive_entry  # noqa: PLC0415

        data = Data()
        data["tag"] = self.tag

        # ── Vehicle geometry ────────────────────────────────────────────────
        geom = getattr(vehicle, "geometry", None) or vehicle
        mass_kg = _get_float(geom, "entry_mass_kg", "mass_kg", default=6.0)
        diameter_m = _get_float(geom, "diameter_m", default=0.20)
        cd = _get_float(geom, "Cd", "cd", default=1.05)
        nose_radius_ratio = _get_float(geom, "nose_radius_ratio", default=0.16)

        # Cuboid geometry for stability + Cd-band analyses (3U defaults if absent)
        length_m_raw = _get_float(geom, "length_m", default=0.0)
        width_m_raw  = _get_float(geom, "width_m",  default=0.0)
        height_m_raw = _get_float(geom, "height_m", default=0.0)
        # Only pass cuboid dims when explicitly set (non-zero); fall back to 3U defaults
        length_m = length_m_raw if length_m_raw > 0.0 else 0.34
        width_m  = width_m_raw  if width_m_raw  > 0.0 else 0.10
        height_m = height_m_raw if height_m_raw > 0.0 else 0.10
        cg_fraction_x = _get_float(geom, "cg_fraction_x", default=0.50)

        # ── EIP conditions from state (with sensible LEO defaults) ──────────
        fpa_deg = float(getattr(state, "eip_fpa_deg", -1.8) or -1.8)
        velocity_ms = float(getattr(state, "eip_velocity_ms", 7700.0) or 7700.0)
        altitude_km = float(getattr(state, "eip_altitude_km", 120.0) or 120.0)
        inclination_deg = float(getattr(state, "inclination_deg", 97.5) or 97.5)

        # ── Run destructive entry analysis ─────────────────────────────────
        try:
            result = compute_destructive_entry(
                mass_kg=mass_kg,
                diameter_m=diameter_m,
                cd=cd,
                fpa_deg=fpa_deg,
                velocity_ms=velocity_ms,
                altitude_km=altitude_km,
                nose_radius_ratio=nose_radius_ratio,
                inclination_deg=inclination_deg,
                length_m=length_m,
                width_m=width_m,
                height_m=height_m,
                cg_fraction_x=cg_fraction_x,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("DestructiveEntry compute failed: %s", exc)
            data["feasible"] = True  # segment does not block architecture feasibility
            data["entry_analysis"] = None
            return data, state

        data["feasible"] = True  # destructive entry is always 'feasible' for the mission
        data["peak_decel_g"] = result.peak_decel_g
        data["peak_heating_rate_W_m2"] = result.peak_heating_rate_W_m2
        data["heat_load_J"] = result.heat_load_J
        data["ablated_mass_fraction"] = result.ablated_mass_fraction
        data["surviving_mass_kg"] = result.surviving_mass_kg
        data["ground_impact_velocity_ms"] = result.ground_impact_velocity_ms
        data["expected_casualty_Ec"] = result.expected_casualty_Ec
        data["ec_mc_p95"] = result.mc_result.ec_p95 if result.mc_result else None
        data["constraint_violated"] = result.constraint_violated
        # Stability and Cd-band fields
        if result.stability_result is not None:
            data["stability_stable"] = result.stability_result.stable
            data["stability_static_margin"] = result.stability_result.static_margin
            data["stability_x_cp_m"] = result.stability_result.x_cp_m
            data["stability_x_cg_m"] = result.stability_result.x_cg_m
        if result.cd_band is not None:
            data["cd_band_heat_load_ratio"] = result.cd_band.heat_load_ratio
            data["cd_band_peak_decel_ratio"] = result.cd_band.peak_decel_ratio
        # Full result stashed for export
        data["entry_analysis"] = result

        # ── Stretch: instrumented TPS in-depth response ─────────────────────
        tps_instrumented = bool(getattr(geom, "tps_instrumented", False))
        stable_for_tps = (
            result.stability_result is None or result.stability_result.stable
        )
        if tps_instrumented and not stable_for_tps:
            log.warning(
                "DestructiveEntry: tps_instrumented=True but stability_result.stable=False "
                "— TPS in-depth response suppressed (attitude not demonstrated stable)"
            )
        if tps_instrumented and stable_for_tps and result.trajectory is not None:
            _run_tps_response(data, result, geom)

        return data, state


def _run_tps_response(
    data: Data,
    entry_result: Any,
    geom: Any,
) -> None:
    """Run 1D transient TPS response and add to data dict (stretch objective)."""
    from analyses.structures.tps_response import compute_tps_in_depth_response  # noqa: PLC0415

    ts = entry_result.trajectory
    if ts is None:
        return

    tps_thickness_m = _get_float(geom, "tps_thickness_m", default=0.005)  # 5 mm default
    sensor_depths_raw = getattr(geom, "tps_sensor_depths_m", None)
    if sensor_depths_raw is None:
        # Default three sensor positions: surface, mid, backface
        sensor_depths = (0.0, tps_thickness_m / 2.0, tps_thickness_m)
    else:
        sensor_depths = tuple(float(d) for d in sensor_depths_raw)

    try:
        tps_result = compute_tps_in_depth_response(
            heating_rates_W_m2=ts.heating_rate_W_m2,
            time_s=ts.time_s,
            thickness_m=tps_thickness_m,
            sensor_depths_m=sensor_depths,
        )
        data["tps_in_depth"] = tps_result
        data["peak_backface_temp_K"] = tps_result.peak_backface_temp_K
        data["time_to_biology_limit_s"] = tps_result.time_to_biology_limit_s
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning("TPS in-depth response failed: %s", exc)
        data["tps_in_depth"] = None
