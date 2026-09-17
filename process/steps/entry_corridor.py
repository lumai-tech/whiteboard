"""Entry-corridor production and its in-memory artefact.

``outputs/entry_corridor.json`` has one writer here.  Consumers receive the
artefact directly instead of reading that file back during the same run.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, cast

import yaml

from process.steps.state import StepStatus

# Plasma-sheath altitude window for RF blackout (D-05). Same values as
# analyses.astrodynamics.visibility, which is the other implementation of
# this window; they must stay in step.
_BLACKOUT_UPPER_KM = 80.0
_BLACKOUT_LOWER_KM = 35.0

if TYPE_CHECKING:
    from schema.mission_model import MissionModel


def _freeze(value: Any) -> Any:
    """Recursively freeze JSON-shaped corridor data for downstream readers."""
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _thaw(value: Any) -> Any:
    """Turn an artefact value back into JSON-shaped data for serialization."""
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


@dataclass(frozen=True)
class EntryCorridorArtefact:
    """Immutable per-scenario entry-corridor data produced once per run."""

    scenarios: Mapping[str, Mapping[str, Any]]

    @classmethod
    def from_records(cls, records: Mapping[str, Mapping[str, Any]]) -> EntryCorridorArtefact:
        """Create an immutable artefact from JSON-shaped scenario records."""
        return cls(_freeze(copy.deepcopy(dict(records))))

    def record_for(self, scenario_name: str) -> Mapping[str, Any] | None:
        """Return one scenario's immutable corridor record, if it exists."""
        return self.scenarios.get(scenario_name)

    def nominal_fpa_deg(self, scenario_name: str, default: float = -1.8) -> float:
        """Return a scenario's nominal FPA using the historical fallback."""
        record = self.record_for(scenario_name)
        return float(record.get("nominal_fpa_deg", default)) if record else default

    def entry_downrange_km(self, scenario_name: str) -> float:
        """Integrate the nominal trajectory directly from the produced artefact."""
        record = self.record_for(scenario_name)
        if not record:
            return 0.0
        nominal = record.get("sizing_trajectories", {}).get("nominal", {})
        time_s = nominal.get("time_s", ())
        velocity_ms = nominal.get("velocity_ms", ())
        if not time_s or not velocity_ms or len(time_s) != len(velocity_ms):
            return 0.0

        cos_fpa = math.cos(math.radians(self.nominal_fpa_deg(scenario_name)))
        downrange_m = 0.0
        for index in range(1, len(time_s)):
            delta_t = time_s[index] - time_s[index - 1]
            if delta_t <= 0.0:
                continue
            velocity_average = 0.5 * (velocity_ms[index] + velocity_ms[index - 1])
            downrange_m += velocity_average * cos_fpa * delta_t
        return downrange_m / 1000.0

    def blackout_intervals(self) -> list[dict[str, float]]:
        """RF blackout window, computed from the produced artefact (D-05).

        Mirrors `analyses.astrodynamics.visibility._extract_blackout_intervals`,
        including its "first scenario carrying a usable nominal trajectory" rule —
        the concepts share an effectively identical blackout window, which is why
        the original took the first it found.

        This exists because the file-reading version made RF blackout evidence
        depend on directory state: on a cold run `outputs/entry_corridor.json` did
        not exist when visibility ran, so the intervals were silently omitted
        ("graceful fallback"), while a warm run picked up the *previous* run's
        file. Contact windows were therefore overstated after `make clean`. Reading
        the in-memory artefact removes the hidden input.
        """
        for record in self.scenarios.values():
            if not isinstance(record, Mapping):
                continue
            nominal = record.get("sizing_trajectories", {}).get("nominal", {})
            time_s = nominal.get("time_s", ())
            altitude_km = nominal.get("altitude_km", ())
            if not time_s or not altitude_km or len(time_s) != len(altitude_km):
                continue
            # Plasma sheath forms ~80 km on entry and clears ~35 km on descent. The
            # trajectory starts at EIP (120 km), so a one-sided test would fire at t=0.
            indices = [
                index
                for index, altitude in enumerate(altitude_km)
                if _BLACKOUT_LOWER_KM <= altitude <= _BLACKOUT_UPPER_KM
            ]
            if indices:
                return [
                    {"start_s": float(time_s[indices[0]]), "end_s": float(time_s[indices[-1]])}
                ]
        return []

    def with_scenario_fields(self, scenario_name: str, fields: Mapping[str, Any]) -> EntryCorridorArtefact:
        """Return a copy with fields added to one scenario record."""
        records = _thaw(self.scenarios)
        if scenario_name not in records:
            return self
        records[scenario_name].update(fields)
        return self.from_records(records)

    def as_json_records(self) -> dict[str, dict[str, Any]]:
        """Return a detached JSON-shaped copy for the one output writer."""
        return cast(dict[str, dict[str, Any]], _thaw(self.scenarios))


def run_entry_corridor_step(
    scenarios_to_run: list[Any],
    constraints_dict: Mapping[str, Any],
    deorbit_results: Mapping[str, Any],
    nominal_eip_fpa_deg: float,
    status: StepStatus,
) -> EntryCorridorArtefact:
    """Produce the entry-corridor artefact at each scenario's nominal point."""
    print("\n--- Entry Corridor ---")
    records: dict[str, dict[str, Any]] = {}
    try:
        from analyses.astrodynamics.entry_corridor import compute_entry_corridor  # noqa: PLC0415
        from analyses.astrodynamics.trajectory import integrate_3dof  # noqa: PLC0415

        constraints_for_corridor = {key: value for key, value in constraints_dict.items() if value is not None}
        for scenario in scenarios_to_run:
            mass_kg = float(scenario.entry_mass_kg)
            diameter_m = float(scenario.diameter_m)
            cd = float(scenario.cd)
            deorbit_for_corridor = deorbit_results.get(scenario.name, {})
            nominal_eip_velocity_ms = float(deorbit_for_corridor.get("eip_velocity_ms", 7800.0))
            corridor = compute_entry_corridor(
                mass_kg=mass_kg,
                diameter_m=diameter_m,
                cd=cd,
                constraints=constraints_for_corridor,
                nominal_fpa_deg=nominal_eip_fpa_deg,
                nominal_velocity_ms=nominal_eip_velocity_ms,
            )

            half_width = 0.5 * corridor.corridor_width_deg if corridor.corridor_width_deg > 0.1 else 0.0
            sizing_trajectories: dict[str, dict[str, list[float]]] = {}
            nominal_trajectory = None
            for trajectory_label, fpa_offset in (
                ("nominal", 0.0),
                ("hf_sizing", +half_width),
                ("hl_sizing", -half_width),
            ):
                trajectory = integrate_3dof(
                    mass_kg=mass_kg,
                    diameter_m=diameter_m,
                    cd=cd,
                    fpa_deg=corridor.nominal_fpa_deg + fpa_offset,
                )
                if trajectory_label == "nominal":
                    nominal_trajectory = trajectory
                if trajectory.time_series is None:
                    sizing_trajectories[trajectory_label] = {
                        "time_s": [],
                        "altitude_km": [],
                        "velocity_ms": [],
                        "heating_rate_W_m2": [],
                    }
                    continue
                sizing_trajectories[trajectory_label] = {
                    "time_s": list(trajectory.time_series.time_s),
                    "altitude_km": list(trajectory.time_series.alt_km),
                    "velocity_ms": list(trajectory.time_series.vel_ms),
                    "heating_rate_W_m2": list(trajectory.time_series.heating_rate_W_m2),
                }

            record = dataclasses.asdict(corridor)
            record["sizing_trajectories"] = sizing_trajectories
            if nominal_trajectory is not None and nominal_trajectory.time_series is not None:
                time_series = nominal_trajectory.time_series
                index_80km = next(
                    (index for index, altitude in enumerate(time_series.alt_km) if altitude < 80.0),
                    None,
                )
                if index_80km is not None and index_80km > 0:
                    record["t_eip_to_80km_s"] = float(time_series.time_s[index_80km] - time_series.time_s[0])
                    record["q_at_80km_W_m2"] = float(time_series.heating_rate_W_m2[index_80km])
                    record["v_at_80km_m_s"] = float(time_series.vel_ms[index_80km])
                else:
                    record["t_eip_to_80km_s"] = None
                    record["q_at_80km_W_m2"] = None
                    record["v_at_80km_m_s"] = None
            else:
                record["t_eip_to_80km_s"] = None
                record["q_at_80km_W_m2"] = None
                record["v_at_80km_m_s"] = None

            record["entry_velocity_inertial_ms"] = float(deorbit_for_corridor.get("eip_velocity_ms", 0.0))
            record["entry_velocity_relative_ms"] = float(deorbit_for_corridor.get("eip_velocity_relative_ms", 0.0))
            heat_load = record.get("Q_total_J_m2")
            record["fpa_within_band"] = corridor.corridor_width_deg > 0.0
            record["heat_flux_passes"] = heat_load is not None and float(heat_load) > 0.0
            records[scenario.name] = record
            print(
                f"[corridor/{scenario.name}] width={corridor.corridor_width_deg:.2f}° "
                f"driver={corridor.tps_design_driver} "
                f"nominal_fpa={corridor.nominal_fpa_deg:.2f}°"
            )
        status.report("corridor", "pass")
        return EntryCorridorArtefact.from_records(records)
    except Exception as exc:
        print(f"Entry corridor error: {exc}")
        status.report("corridor", "error")
        # Preserve the historical partial-result behaviour: a later scenario may
        # fail after earlier scenarios were computed successfully.
        return EntryCorridorArtefact.from_records(records)


def add_eip_ground_station_contact(
    artefact: EntryCorridorArtefact,
    mission: MissionModel,
    scenarios_to_run: list[Any],
    status: StepStatus,
) -> EntryCorridorArtefact:
    """Return the artefact augmented with the EIP contact result for each scenario."""
    print("\n--- GS Contact at EIP (REQ-MA-07) ---")
    augmented = artefact
    try:
        from analyses.astrodynamics.visibility import back_calculate_eip  # noqa: PLC0415

        stations: list[dict[str, Any]] = yaml.safe_load(Path("data/ground_stations.yaml").read_text()).get(
            "ground_stations", []
        )
        shared = mission.shared
        inclination_deg = shared.inclination_deg if shared.inclination_deg is not None else 97.5
        recovery = getattr(mission, "recovery_zone", None) or {}
        if hasattr(recovery, "model_dump"):
            recovery = recovery.model_dump()
        elif not isinstance(recovery, dict):
            recovery = {
                "centre_lat_deg": getattr(recovery, "centre_lat_deg", 51.5),
                "centre_lon_deg": getattr(recovery, "centre_lon_deg", -1.8),
            }
        recovery_latitude = float(recovery.get("centre_lat_deg", 51.5))
        recovery_longitude = float(recovery.get("centre_lon_deg", -1.8))
        for scenario in scenarios_to_run:
            if augmented.record_for(scenario.name) is None:
                continue
            downrange_km = augmented.entry_downrange_km(scenario.name)
            if downrange_km <= 0.0:
                downrange_km = 1050.0
            eip_latitude, eip_longitude = back_calculate_eip(
                recovery_lat_deg=recovery_latitude,
                recovery_lon_deg=recovery_longitude,
                incl_deg=inclination_deg,
                entry_downrange_km=downrange_km,
            )
            eip_latitude_rad = math.radians(eip_latitude)
            eip_longitude_rad = math.radians(eip_longitude)
            best_elevation_deg = -90.0
            best_range_km: float | None = None
            for station in stations:
                station_latitude_rad = math.radians(float(station.get("lat_deg", 0.0)))
                station_longitude_rad = math.radians(float(station.get("lon_deg", 0.0)))
                latitude_difference = eip_latitude_rad - station_latitude_rad
                longitude_difference = eip_longitude_rad - station_longitude_rad
                angle_term = (
                    math.sin(latitude_difference / 2) ** 2
                    + math.cos(station_latitude_rad)
                    * math.cos(eip_latitude_rad)
                    * math.sin(longitude_difference / 2) ** 2
                )
                central_angle = 2.0 * math.asin(math.sqrt(min(angle_term, 1.0)))
                earth_radius_km = 6371.0
                eip_altitude_km = 120.0
                orbital_radius_km = earth_radius_km + eip_altitude_km
                numerator = math.cos(central_angle) * orbital_radius_km - earth_radius_km
                denominator = math.sqrt(
                    earth_radius_km**2
                    + orbital_radius_km**2
                    - 2.0 * earth_radius_km * orbital_radius_km * math.cos(central_angle)
                )
                elevation_deg = math.degrees(math.asin(max(-1.0, min(1.0, numerator / max(denominator, 1e-9)))))
                if elevation_deg > best_elevation_deg:
                    best_elevation_deg = elevation_deg
                    best_range_km = denominator
            contact = best_elevation_deg >= 5.0
            augmented = augmented.with_scenario_fields(
                scenario.name,
                {
                    "gs_elevation_at_eip_deg": round(best_elevation_deg, 2) if stations else None,
                    "gs_range_at_eip_km": (round(best_range_km, 1) if stations and best_range_km is not None else None),
                    "ground_contact_at_eip": contact if stations else None,
                },
            )
            print(
                f"[GS-EIP/{scenario.name}] best_el={best_elevation_deg:.1f}°  "
                f"range={best_range_km:.0f} km  contact={'YES' if contact else 'NO'}"
            )
        status.report("gs_contact_eip", "pass")
        return augmented
    except Exception as exc:
        print(f"GS contact at EIP error: {exc}")
        status.report("gs_contact_eip", "error")
        return augmented


def write_entry_corridor(
    artefact: EntryCorridorArtefact,
    status: StepStatus,
    output_path: str | Path = "outputs/entry_corridor.json",
) -> None:
    """Write the completed entry-corridor artefact exactly once."""
    try:
        Path(output_path).write_text(json.dumps(artefact.as_json_records(), indent=2, allow_nan=True))
    except Exception as exc:
        print(f"Entry corridor output error: {exc}")
        status.report("corridor", "error")
