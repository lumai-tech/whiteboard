"""Selected-configuration resolution for the evidence-projection layer.

Resolves which launch vehicle, host platform and orbit-access context the
selected scenario implies, from mission inputs plus the result store. Consumed by
every board; owns no board's evidence."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

from pathlib import Path
from typing import Any

from process.platform.api._support import (
    _load_yaml,
    _platform_candidate_blocks,
    _platform_option_key,
    _selected_scenario_features,
    _to_float,
)
from schema.scenario_model import ScenarioFeature


def _resolve_orbit_access_context(
    *,
    mission: dict[str, Any],
    mission_entry: dict[str, Any],
    run_metadata: dict[str, Any],
) -> dict[str, Any]:
    launch = mission.get("launch")
    launch = launch if isinstance(launch, dict) else {}
    shared = mission.get("shared")
    shared = shared if isinstance(shared, dict) else {}
    orbit_alt_raw = shared.get("orbit_alt_km")
    orbit_target = (
        _to_float(orbit_alt_raw.get("value"))
        if isinstance(orbit_alt_raw, dict)
        else _to_float(orbit_alt_raw)
    )
    required_power = _to_float(shared.get("average_power_W"))
    required_volume_u = _to_float(
        (mission_entry.get("reentry_kit") or {}).get("entry_kit_total_volume_U")
    )
    if required_volume_u is None:
        payload_volume_m3 = _to_float(
            ((mission_entry.get("vehicle") or {}).get("payload") or {}).get("volume_m3")
        )
        if payload_volume_m3 is not None:
            required_volume_u = payload_volume_m3 / 0.001
    required_mass_kg = _to_float(mission_entry.get("payload_mass_kg")) or _to_float(
        mission_entry.get("entry_mass_kg")
    )
    has_external_platform = _has_external_platform_control(run_metadata)
    onboard_capability = run_metadata.get("onboard_vehicle_capability")
    onboard_capability = onboard_capability if isinstance(onboard_capability, dict) else {}
    candidates = (
        _collect_platform_candidates(
            mission,
            features=_selected_scenario_features(run_metadata),
        )
        if has_external_platform
        else []
    )
    selected, notes = _select_platform_candidate(
        candidates=candidates,
        required_volume_u=required_volume_u,
        required_mass_kg=required_mass_kg,
        required_power_w=required_power,
        orbit_target_km=orbit_target,
        preferred_platform_key=(
            str(run_metadata.get("selected_host_platform_key"))
            if isinstance(run_metadata.get("selected_host_platform_key"), str)
            else None
        ),
    )
    if not has_external_platform:
        selected = dict(onboard_capability) if onboard_capability else None
        notes = [
            "This scenario is a self-contained vehicle; onboard bus functions are not an external host selection.",
            "The launch-vehicle interface is the primary external accommodation boundary.",
        ]
    launch_context = _resolve_launch_vehicle_selection(
        mission=mission,
        run_metadata=run_metadata,
    )
    selected = selected or {}
    selected_key = (
        str(selected.get("__platform_key"))
        if isinstance(selected.get("__platform_key"), str)
        else None
    )
    return {
        "launch_schedule": (
            str(launch.get("schedule"))
            if isinstance(launch.get("schedule"), str)
            else None
        ),
        "launch_rideshare": (
            launch.get("rideshare")
            if isinstance(launch.get("rideshare"), bool)
            else None
        ),
        "launch_vehicle_options": launch_context["launch_vehicle_options"],
        "selected_launch_vehicle": launch_context["selected_launch_vehicle"],
        "launch_provider_options": launch_context["launch_provider_options"],
        "selected_launch_provider": launch_context["selected_launch_provider"],
        "selected_launch_nominal_inclination_deg": launch_context["selected_launch_nominal_inclination_deg"],
        "selected_launch_nominal_altitude_km": launch_context["selected_launch_nominal_altitude_km"],
        "selected_platform": selected,
        "selected_host_platform_key": selected_key,
        "host_platform_options": _host_platform_options_from_candidates(candidates),
        "orbit_target_km": orbit_target,
        "required_volume_u": required_volume_u,
        "required_mass_kg": required_mass_kg,
        "notes": notes,
    }


def _has_external_platform_control(run_metadata: dict[str, Any]) -> bool:
    controls = run_metadata.get("scenario_parameter_controls")
    if not isinstance(controls, list):
        return False
    return any(
        isinstance(control, dict)
        and control.get("selection_field") == "selected_host_platform_key"
        for control in controls
    )


def _resolve_launch_vehicle_selection(
    *,
    mission: dict[str, Any],
    run_metadata: dict[str, Any],
) -> dict[str, Any]:
    vehicles = _collect_launch_vehicle_candidates(mission)

    launch = mission.get("launch")
    launch = launch if isinstance(launch, dict) else {}
    requested_vehicle = (
        str(run_metadata.get("selected_launch_vehicle")).strip()
        if isinstance(run_metadata.get("selected_launch_vehicle"), str)
        else ""
    )
    requested_provider = (
        str(run_metadata.get("selected_launch_provider")).strip()
        if isinstance(run_metadata.get("selected_launch_provider"), str)
        else ""
    )
    mission_launch_provider = (
        str(launch.get("provider")).strip()
        if isinstance(launch.get("provider"), str)
        else ""
    )

    selected_vehicle: dict[str, Any] | None = None
    search_tokens = [
        requested_vehicle,
        requested_provider,
        mission_launch_provider,
    ]
    for token in search_tokens:
        if not token:
            continue
        for candidate in vehicles:
            name = str(candidate.get("name") or "").strip()
            provider = str(candidate.get("provider") or "").strip()
            if token == name or token == provider:
                selected_vehicle = candidate
                break
        if selected_vehicle is not None:
            break
    if selected_vehicle is None and vehicles and not search_tokens:
        selected_vehicle = vehicles[0]

    selected_name = (
        str(selected_vehicle.get("name"))
        if selected_vehicle and isinstance(selected_vehicle.get("name"), str)
        else (
            requested_vehicle
            or mission_launch_provider
            or None
        )
    )
    selected_provider = (
        str(selected_vehicle.get("provider"))
        if selected_vehicle and isinstance(selected_vehicle.get("provider"), str)
        else (requested_provider or mission_launch_provider or None)
    )

    launch_vehicle_options: list[str] = []
    launch_provider_options: list[str] = []
    for vehicle in vehicles:
        name = str(vehicle.get("name") or "").strip()
        provider = str(vehicle.get("provider") or "").strip()
        if name and name not in launch_vehicle_options:
            launch_vehicle_options.append(name)
        if provider and provider not in launch_provider_options:
            launch_provider_options.append(provider)

    return {
        "launch_vehicle_options": launch_vehicle_options,
        "selected_launch_vehicle": selected_name,
        "launch_provider_options": launch_provider_options,
        "selected_launch_provider": selected_provider,
        "selected_launch_nominal_inclination_deg": (
            _to_float(selected_vehicle.get("nominal_inclination_deg"))
            if selected_vehicle is not None
            else None
        ),
        "selected_launch_nominal_altitude_km": (
            (
                _to_float(selected_vehicle.get("nominal_altitude_km"))
                or _to_float(selected_vehicle.get("altitude_km"))
            )
            if selected_vehicle is not None
            else None
        ),
    }


def _collect_launch_vehicle_candidates(mission: dict[str, Any]) -> list[dict[str, Any]]:
    vehicles: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add_vehicle(raw: Any) -> None:
        if isinstance(raw, str):
            name = raw.strip()
            if not name:
                return
            key = f"name::{name}"
            if key in seen:
                return
            seen.add(key)
            vehicles.append({"name": name, "provider": name})
            return
        if not isinstance(raw, dict):
            return
        candidate = dict(raw)
        name = str(
            candidate.get("name")
            or candidate.get("vehicle")
            or candidate.get("model")
            or ""
        ).strip()
        provider = str(
            candidate.get("provider")
            or candidate.get("vendor")
            or ""
        ).strip()
        if not name and provider:
            name = provider
        if not name:
            return
        key = f"name::{name}"
        if key in seen:
            return
        seen.add(key)
        candidate["name"] = name
        candidate["provider"] = provider or None
        vehicles.append(candidate)

    launch = mission.get("launch")
    if isinstance(launch, dict):
        if launch.get("vehicle") or launch.get("name"):
            add_vehicle({
                "name": launch.get("vehicle") or launch.get("name"),
                "provider": launch.get("provider"),
            })

    for key in ["launch_vehicles", "launch_options", "launch_candidates", "launch_providers"]:
        block = mission.get(key)
        if not isinstance(block, list):
            continue
        for item in block:
            add_vehicle(item)

    catalogue_path = Path("data/launch_vehicles.yaml")
    if catalogue_path.exists():
        catalogue = _load_yaml(catalogue_path) or {}
        if isinstance(catalogue, dict):
            for item in catalogue.get("launch_vehicles", []):
                add_vehicle(item)

    return vehicles


def _collect_platform_candidates(
    mission: dict[str, Any],
    *,
    features: frozenset[ScenarioFeature] = frozenset(),
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for block_name in _platform_candidate_blocks(features):
        block = mission.get(block_name)
        if not isinstance(block, list):
            continue
        for idx, item in enumerate(block):
            if not isinstance(item, dict):
                continue
            candidate = dict(item)
            candidate["__source_block"] = block_name
            key = _platform_option_key(candidate, idx, block_name, seen_keys)
            candidate["__platform_key"] = key
            candidates.append(candidate)
    return candidates


def _host_platform_options_from_candidates(
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    options: list[dict[str, Any]] = []
    for candidate in candidates:
        key = candidate.get("__platform_key")
        if not isinstance(key, str):
            continue
        vendor = str(candidate.get("vendor") or "").strip()
        model = str(candidate.get("model") or "").strip()
        label = f"{vendor} {model}".strip() or key
        options.append(
            {
                "key": key,
                "label": label,
                "vendor": vendor or None,
                "model": model or None,
                "source_block": (
                    str(candidate.get("__source_block"))
                    if isinstance(candidate.get("__source_block"), str)
                    else None
                ),
                "form_factor": (
                    str(candidate.get("form_factor"))
                    if isinstance(candidate.get("form_factor"), str)
                    else None
                ),
                "orbit_alt_km": _to_float(candidate.get("orbit_alt_km")),
                "max_prop_kg": _to_float(candidate.get("max_prop_kg")),
                "isp_s": _to_float(candidate.get("isp_s")),
                "thrust_n": _to_float(candidate.get("thrust_N")),
                "burn_power_w": _to_float(candidate.get("burn_power_W")),
                "avg_power_w": _to_float(candidate.get("avg_power_W")),
                "max_payload_mass_kg": _to_float(candidate.get("max_payload_mass_kg")),
                "available_payload_volume_u": _to_float(candidate.get("available_payload_volume_U")),
            }
        )
    return options


def _select_platform_candidate(
    *,
    candidates: list[dict[str, Any]],
    required_volume_u: float | None,
    required_mass_kg: float | None,
    required_power_w: float | None,
    orbit_target_km: float | None,
    preferred_platform_key: str | None = None,
) -> tuple[dict[str, Any] | None, list[str]]:
    preferred_key = (
        preferred_platform_key.strip()
        if isinstance(preferred_platform_key, str)
        else ""
    )
    if preferred_key:
        for candidate in candidates:
            candidate_key = candidate.get("__platform_key")
            if isinstance(candidate_key, str) and candidate_key == preferred_key:
                notes: list[str] = ["Selected host platform override is active."]
                volume_u = _to_float(candidate.get("available_payload_volume_U"))
                if required_volume_u is not None and volume_u is not None:
                    if volume_u >= required_volume_u:
                        notes.append(
                            f"Volume fit: {volume_u:.1f}U >= {required_volume_u:.1f}U requirement."
                        )
                    else:
                        notes.append(
                            f"Volume shortfall: {volume_u:.1f}U < {required_volume_u:.1f}U requirement."
                        )
                return candidate, notes

    best_candidate: dict[str, Any] | None = None
    best_score = float("-inf")
    best_notes: list[str] = []
    for candidate in candidates:
        score = 0.0
        notes: list[str] = []
        volume_u = _to_float(candidate.get("available_payload_volume_U"))
        if required_volume_u is not None and volume_u is not None:
            if volume_u >= required_volume_u:
                score += 2.0
                notes.append(
                    f"Volume fit: {volume_u:.1f}U >= {required_volume_u:.1f}U requirement."
                )
            else:
                score -= 3.0
                notes.append(
                    f"Volume shortfall: {volume_u:.1f}U < {required_volume_u:.1f}U requirement."
                )
        max_prop = _to_float(candidate.get("max_prop_kg"))
        isp_s = _to_float(candidate.get("isp_s"))
        if max_prop is not None and isp_s is not None:
            dv_proxy = max_prop * isp_s
            score += min(2.0, dv_proxy / 80.0)
            notes.append(f"De-orbit capability proxy: max_prop*Isp={dv_proxy:.1f}.")
        power_w = _to_float(candidate.get("avg_power_W"))
        if required_power_w is not None and power_w is not None:
            if power_w >= required_power_w:
                score += 1.0
                notes.append(
                    f"Power fit: {power_w:.1f}W >= {required_power_w:.1f}W requirement."
                )
            else:
                score -= 1.0
                notes.append(
                    f"Power gap: {power_w:.1f}W < {required_power_w:.1f}W requirement."
                )
        orbit_alt_km = _to_float(candidate.get("orbit_alt_km"))
        if orbit_target_km is not None and orbit_alt_km is not None:
            alt_delta = abs(orbit_alt_km - orbit_target_km)
            score += max(0.0, 1.0 - (alt_delta / 300.0))
            notes.append(
                f"Orbit fit delta: {alt_delta:.0f} km to target altitude."
            )
        if required_mass_kg is not None:
            dry_mass = _to_float(candidate.get("dry_mass_kg"))
            if dry_mass is not None:
                notes.append(
                    f"Payload/entry mass requirement: {required_mass_kg:.1f} kg (candidate dry mass {dry_mass:.1f} kg)."
                )
        if score > best_score:
            best_score = score
            best_candidate = candidate
            best_notes = notes
    if best_candidate is None:
        return None, ["No platform candidates available in mission catalogue."]
    return best_candidate, best_notes
