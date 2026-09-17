"""Run the bounded synthetic site × catalogue-product targeting campaign.

This is intentionally not a platform scenario runner: it writes one explicit
campaign artefact and never changes ordinary scenario outputs or their runtime
budget.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from time import perf_counter
from typing import Any

import yaml

from analyses.astrodynamics.oed_campaign import campaign_axis_points, screen_campaign_cell
from analyses.astrodynamics.oed_targeting import LandingTargetingContext
from schema.oed import (
    CoarseEntryCorridor,
    EntryVehicleModel,
    EnvironmentModel,
    FiniteBurnScreeningRequest,
    FlatTerrainModel,
    LaunchInsertionEnvelope,
    ParachuteDescentSystem,
    RecoveryAreaModel,
    StateVectorTargetingRequest,
    SyntheticTargetingCampaignResult,
    WindLayer,
)

_LAUNCH_CATALOGUE_PATHS = (
    "data/catalogue/launch/ariane6_leo.yaml",
    "data/catalogue/launch/falcon9_bandwagon.yaml",
    "data/catalogue/launch/falcon9_transporter.yaml",
    "data/catalogue/launch/rocketlab_electron.yaml",
)
_REFERENCE_RADIUS_M = 6_378_137.0


def run_campaign(
    *,
    campaign_version: str,
    scenario_paths: tuple[Path, ...],
    raan_values_deg: tuple[float, ...],
    launch_product_tags: tuple[str, ...] = (),
    altitude_axes: tuple[str, ...] = (),
    inclination_axes: tuple[str, ...] = (),
    local_delta_v_pointing_refinement: bool = True,
    progress_out: Path | None = None,
    max_cells: int | None = None,
) -> SyntheticTargetingCampaignResult:
    """Run each requested site/product/cell/phasing combination independently."""
    if not raan_values_deg:
        raise ValueError("campaign requires at least one explicit synthetic RAAN value")
    started = perf_counter()
    requested_products = set(launch_product_tags)
    envelopes = tuple(
        envelope
        for envelope in _load_launch_envelopes()
        if not requested_products or envelope.vehicle_tag in requested_products
    )
    if requested_products and not envelopes:
        raise ValueError("campaign launch-product filter matched no catalogue products")
    total_cell_count = _campaign_cell_count(
        scenario_count=len(scenario_paths),
        envelopes=envelopes,
        raan_values_deg=raan_values_deg,
        altitude_axes=altitude_axes,
        inclination_axes=inclination_axes,
        max_cells=max_cells,
    )
    cells = []
    _write_progress(
        path=progress_out,
        campaign_version=campaign_version,
        total_cell_count=total_cell_count,
        cells=cells,
        started=started,
        status="running",
    )
    try:
        for scenario_path in scenario_paths:
            request, burn_execution, context = _scenario_inputs(scenario_path)
            for envelope in envelopes:
                altitudes = campaign_axis_points(
                    envelope.altitude_min_km,
                    envelope.altitude_nominal_km,
                    envelope.altitude_max_km,
                )
                inclinations = campaign_axis_points(
                    envelope.inclination_min_deg,
                    envelope.inclination_nominal_deg,
                    envelope.inclination_max_deg,
                )
                for altitude_axis, altitude_km in altitudes:
                    if altitude_axes and altitude_axis not in altitude_axes:
                        continue
                    for inclination_axis, inclination_deg in inclinations:
                        if inclination_axes and inclination_axis not in inclination_axes:
                            continue
                        for raan_deg in raan_values_deg:
                            cells.append(
                                screen_campaign_cell(
                                    campaign_version=campaign_version,
                                    recovery_site_id=request.recovery_site_id,
                                    launch_envelope=envelope,
                                    altitude_axis=altitude_axis,
                                    inclination_axis=inclination_axis,
                                    altitude_km=altitude_km,
                                    inclination_deg=inclination_deg,
                                    synthetic_raan_deg=raan_deg,
                                    template_request=request,
                                    burn_execution=burn_execution,
                                    context=context,
                                    reference_radius_m=_REFERENCE_RADIUS_M,
                                    local_delta_v_pointing_refinement=local_delta_v_pointing_refinement,
                                )
                            )
                            _write_progress(
                                path=progress_out,
                                campaign_version=campaign_version,
                                total_cell_count=total_cell_count,
                                cells=cells,
                                started=started,
                                status="running",
                            )
                            if max_cells is not None and len(cells) >= max_cells:
                                return _completed_result_with_progress(
                                    campaign_version, cells, started, total_cell_count, progress_out
                                )
    except Exception as exc:
        _write_progress(
            path=progress_out,
            campaign_version=campaign_version,
            total_cell_count=total_cell_count,
            cells=cells,
            started=started,
            status="failed",
            error=f"{type(exc).__name__}: {exc}",
        )
        raise
    return _completed_result_with_progress(campaign_version, cells, started, total_cell_count, progress_out)


def _campaign_cell_count(
    *,
    scenario_count: int,
    envelopes: tuple[LaunchInsertionEnvelope, ...],
    raan_values_deg: tuple[float, ...],
    altitude_axes: tuple[str, ...],
    inclination_axes: tuple[str, ...],
    max_cells: int | None,
) -> int:
    per_site = 0
    for envelope in envelopes:
        altitude_count = sum(
            not altitude_axes or axis in altitude_axes
            for axis, _ in campaign_axis_points(
                envelope.altitude_min_km,
                envelope.altitude_nominal_km,
                envelope.altitude_max_km,
            )
        )
        inclination_count = sum(
            not inclination_axes or axis in inclination_axes
            for axis, _ in campaign_axis_points(
                envelope.inclination_min_deg,
                envelope.inclination_nominal_deg,
                envelope.inclination_max_deg,
            )
        )
        per_site += altitude_count * inclination_count * len(raan_values_deg)
    total = scenario_count * per_site
    return min(total, max_cells) if max_cells is not None else total


def _completed_result_with_progress(
    campaign_version: str,
    cells: list[Any],
    started: float,
    total_cell_count: int,
    progress_out: Path | None,
) -> SyntheticTargetingCampaignResult:
    result = _result(campaign_version, cells, started)
    _write_progress(
        path=progress_out,
        campaign_version=campaign_version,
        total_cell_count=total_cell_count,
        cells=cells,
        started=started,
        status="complete",
    )
    return result


def _write_progress(
    *,
    path: Path | None,
    campaign_version: str,
    total_cell_count: int,
    cells: list[Any],
    started: float,
    status: str,
    error: str | None = None,
) -> None:
    """Atomically write operational campaign status; it is not campaign evidence."""
    if path is None:
        return
    last_cell = cells[-1] if cells else None
    payload = {
        "campaign_version": campaign_version,
        "status": status,
        "completed_cell_count": len(cells),
        "total_cell_count": total_cell_count,
        "elapsed_ms": round((perf_counter() - started) * 1_000),
        "outcome_counts": dict(sorted(Counter(cell.outcome for cell in cells).items())),
        "last_completed_cell": (
            None
            if last_cell is None
            else {
                "recovery_site_id": last_cell.recovery_site_id,
                "launch_product": last_cell.launch_envelope.vehicle_tag,
                "altitude_axis": last_cell.altitude_axis,
                "inclination_axis": last_cell.inclination_axis,
                "synthetic_raan_deg": last_cell.synthetic_raan_deg,
                "outcome": last_cell.outcome,
            }
        ),
        "error": error,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(f".{path.name}.tmp")
    temporary_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    temporary_path.replace(path)


def _result(campaign_version: str, cells: list[Any], started: float) -> SyntheticTargetingCampaignResult:
    return SyntheticTargetingCampaignResult(
        campaign_version=campaign_version,
        cells=tuple(cells),
        elapsed_ms=round((perf_counter() - started) * 1_000),
        cache_status="disabled",
        limitations=(
            "Synthetic catalogue-cell phasing is not a provider launch or separation commitment.",
            "No campaign result is a containment probability, guidance qualification or recovery authorisation.",
        ),
    )


def _scenario_inputs(
    path: Path,
) -> tuple[StateVectorTargetingRequest, Any, LandingTargetingContext]:
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, Mapping):
        raise ValueError(f"{path} must contain a scenario mapping")
    phases = raw.get("phases")
    if not isinstance(phases, list):
        raise ValueError(f"{path} must contain phases")
    phase = next((item for item in phases if item.get("id") == "p_service_deorbit"), None)
    if not isinstance(phase, Mapping) or not isinstance(phase.get("state"), Mapping):
        raise ValueError(f"{path} lacks p_service_deorbit state")
    state = phase["state"]
    targeting = StateVectorTargetingRequest.model_validate(state["state_vector_targeting"])
    finite_burn = FiniteBurnScreeningRequest.model_validate(state["finite_burn_screening"])
    entry = _mapping(state, "geographic_entry")
    descent = _mapping(state, "geographic_descent")
    context = LandingTargetingContext(
        body_id=targeting.body_id,
        corridor=CoarseEntryCorridor.model_validate(finite_burn.corridor),
        vehicle=EntryVehicleModel.model_validate(entry["vehicle"]),
        environment=EnvironmentModel.model_validate(entry["environment"]),
        descent_system=ParachuteDescentSystem.model_validate(descent["descent_system"]),
        wind_mode=str(descent["wind_mode"]),
        wind_layers=tuple(WindLayer.model_validate(value) for value in descent["wind_layers"]),
        wind_maturity=str(descent["wind_maturity"]),
        wind_source=str(descent["wind_source"]),
        wind_limitations=tuple(descent.get("wind_limitations", ())),
        terrain=FlatTerrainModel.model_validate(descent["terrain"]),
        recovery_area=RecoveryAreaModel.model_validate(descent["recovery_area"]),
    )
    return targeting, finite_burn.burn_execution, context


def _mapping(raw: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = raw.get(key)
    if not isinstance(value, Mapping):
        raise ValueError(f"campaign scenario requires a {key} mapping")
    return value


def _load_launch_envelopes() -> tuple[LaunchInsertionEnvelope, ...]:
    envelopes = []
    for source in _LAUNCH_CATALOGUE_PATHS:
        raw = yaml.safe_load(Path(source).read_text())
        products = raw.get("products") if isinstance(raw, Mapping) else None
        if not isinstance(products, list):
            raise ValueError(f"{source} lacks launch products")
        for product in products:
            performance = product.get("performance") if isinstance(product, Mapping) else None
            if not isinstance(performance, Mapping):
                raise ValueError(f"{source} contains an invalid launch product")
            envelopes.append(
                LaunchInsertionEnvelope(
                    vehicle_tag=str(product["tag"]),
                    vehicle_name=str(product["model"]),
                    catalogue_source=source,
                    inclination_min_deg=float(performance["inclination_min_deg"]),
                    inclination_nominal_deg=float(performance["nominal_inclination_deg"]),
                    inclination_max_deg=float(performance["inclination_max_deg"]),
                    altitude_min_km=float(performance["altitude_min_km"]),
                    altitude_nominal_km=float(performance["nominal_altitude_km"]),
                    altitude_max_km=float(performance["altitude_max_km"]),
                )
            )
    return tuple(envelopes)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign-version", required=True)
    parser.add_argument("--scenario", action="append", required=True, type=Path)
    parser.add_argument("--raan-deg", action="append", required=True, type=float)
    parser.add_argument("--launch-product", action="append", default=[])
    parser.add_argument("--altitude-axis", action="append", choices=("minimum", "nominal", "maximum"), default=[])
    parser.add_argument("--inclination-axis", action="append", choices=("minimum", "nominal", "maximum"), default=[])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--progress-out",
        type=Path,
        help="optional atomic operational progress sidecar; not campaign evidence",
    )
    parser.add_argument("--max-cells", type=int)
    parser.add_argument(
        "--coarse-delta-v-pointing-only",
        action="store_true",
        help="omit local delta-v/pointing refinement; retain epoch refinement",
    )
    args = parser.parse_args()
    result = run_campaign(
        campaign_version=args.campaign_version,
        scenario_paths=tuple(args.scenario),
        raan_values_deg=tuple(args.raan_deg),
        launch_product_tags=tuple(args.launch_product),
        altitude_axes=tuple(args.altitude_axis),
        inclination_axes=tuple(args.inclination_axis),
        local_delta_v_pointing_refinement=not args.coarse_delta_v_pointing_only,
        progress_out=args.progress_out,
        max_cells=args.max_cells,
    )
    args.out.write_text(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
