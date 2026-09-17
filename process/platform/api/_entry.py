"""Entry-board projections: TPS evidence, candidate rows, entry corridor."""

# Extracted verbatim from api/app.py during Arc B1. Behaviour is unchanged;
# see docs/reference/logs/ARC-B1-EXECUTION-LOG.md.

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import yaml

from analyses.structures.entry_tps_fidelity import (
    TPS_METHOD_ENGINEERING_CORRELATION,
)
from process.platform.api._constants import (
    _ENTRY_TPS_FIDELITY_METHODS,
    _TPS_MATERIAL_CANDIDATES,
    _UQ_MODE_MARGIN_DISPLAY_SCALARS,
)
from process.platform.api._support import (
    _find_mission_entry,
    _load_json,
    _normalize_uq_mode,
    _resolve_concept_from_mission,
    _to_float,
)
from process.platform.api.models import (
    EntryTPSEvidenceResponse,
    TPSCandidateRow,
)
from process.platform.result_store import ResultStore


def _uq_margin_factor(uq_mode: str) -> float:
    return _UQ_MODE_MARGIN_DISPLAY_SCALARS.get(_normalize_uq_mode(uq_mode), 1.0)


def _build_entry_tps_evidence(
    store: ResultStore,
    mission: dict[str, Any],
    outputs_dir: Path,
    requested_concept: str | None,
    uq_mode: str,
) -> EntryTPSEvidenceResponse:
    run_metadata = store.run_metadata or {}
    selected_architecture = str(run_metadata.get("selected_architecture") or "unknown")
    selected_concept = _resolve_concept_from_mission(
        mission=mission,
        selected_architecture=selected_architecture,
        selected_concept=str(run_metadata.get("selected_concept") or ""),
        requested_concept=requested_concept,
    )

    records = {record.id: record for record in store.records}
    entry_tps_record = records.get("mission.entry_tps")
    warnings: list[str] = []
    if entry_tps_record is not None:
        tps_values = entry_tps_record.values
        fidelity_rung = (
            str(tps_values.get("fidelity_rung"))
            if isinstance(tps_values.get("fidelity_rung"), str)
            else None
        )
        char_state_allowed = fidelity_rung in {"L2", "L3"}
        filtered_physics_claims = [
            str(v)
            for v in (tps_values.get("physics_claims") or [])
            if isinstance(v, str)
        ]
        if not char_state_allowed:
            filtered_physics_claims = [
                claim
                for claim in filtered_physics_claims
                if "in-depth material response" not in claim.lower()
                and "char state" not in claim.lower()
                and "decomposition" not in claim.lower()
            ]
        candidate_rows_raw = tps_values.get("candidate_rows", [])
        rows: list[TPSCandidateRow] = []
        if isinstance(candidate_rows_raw, list):
            for row in candidate_rows_raw:
                if not isinstance(row, dict):
                    continue
                rows.append(
                    TPSCandidateRow(
                        material=str(row.get("material") or "unknown"),
                        source=str(row.get("source") or "result-store"),
                        density_kg_m3=_to_float(row.get("density_kg_m3")),
                        h_abl_j_kg=_to_float(row.get("h_abl_j_kg")),
                        k_w_mk=_to_float(row.get("k_w_mk")),
                        min_gauge_m=_to_float(row.get("min_gauge_m")),
                        engineering_correlation_thickness_mm=_to_float(
                            row.get("engineering_correlation_thickness_mm")
                            if row.get("engineering_correlation_thickness_mm") is not None
                            else row.get("engineering_thickness_mm")
                        ),
                        penetration_heuristic_thickness_mm=_to_float(
                            row.get("penetration_heuristic_thickness_mm")
                            if row.get("penetration_heuristic_thickness_mm") is not None
                            else row.get("dec_braun_thickness_mm")
                        ),
                        conduction_constant_property_thickness_mm=_to_float(
                            row.get("conduction_constant_property_thickness_mm")
                        ),
                        recommended_thickness_mm=_to_float(row.get("recommended_thickness_mm")),
                        estimated_mass_kg=_to_float(row.get("estimated_mass_kg")),
                        recession_depth_mm=_to_float(row.get("recession_depth_mm")),
                        char_depth_mm=(
                            _to_float(row.get("char_depth_mm"))
                            if char_state_allowed
                            else None
                        ),
                        fidelity_method=(
                            str(row.get("fidelity_method"))
                            if isinstance(row.get("fidelity_method"), str)
                            else None
                        ),
                        state=str(row.get("state") or "open"),
                        note=(
                            str(row.get("note"))
                            if isinstance(row.get("note"), str)
                            else None
                        ),
                    )
                )
        wall_temperature_time_s = [
            float(v)
            for v in (tps_values.get("wall_temperature_time_s") or [])
            if isinstance(v, (int, float))
        ]
        wall_temperature_surface_k = [
            float(v)
            for v in (tps_values.get("wall_temperature_surface_k") or [])
            if isinstance(v, (int, float))
        ]
        wall_temperature_backface_k = [
            float(v)
            for v in (tps_values.get("wall_temperature_backface_k") or [])
            if isinstance(v, (int, float))
        ]
        in_depth_sensor_depths_m = [
            float(v)
            for v in (tps_values.get("in_depth_sensor_depths_m") or [])
            if isinstance(v, (int, float))
        ]
        in_depth_temperature_profiles_k = [
            [float(sample) for sample in row if isinstance(sample, (int, float))]
            for row in (tps_values.get("in_depth_temperature_profiles_k") or [])
            if isinstance(row, list)
        ]
        in_depth_char_fraction_profiles = (
            [
                [float(sample) for sample in row if isinstance(sample, (int, float))]
                for row in (tps_values.get("in_depth_char_fraction_profiles") or [])
                if isinstance(row, list)
            ]
            if char_state_allowed
            else []
        )
        in_depth_char_final_profile = (
            [
                float(v)
                for v in (tps_values.get("in_depth_char_final_profile") or [])
                if isinstance(v, (int, float))
            ]
            if char_state_allowed
            else []
        )

        def _peak_time_for_series(time_s: list[float], series: list[float]) -> float | None:
            if not time_s or len(time_s) != len(series):
                return None
            max_index = max(range(len(series)), key=series.__getitem__)
            return float(time_s[max_index])

        wall_temperature_sample_count = (
            len(wall_temperature_time_s)
            if (
                len(wall_temperature_time_s) >= 2
                and len(wall_temperature_surface_k) == len(wall_temperature_time_s)
                and len(wall_temperature_backface_k) == len(wall_temperature_time_s)
            )
            else None
        )
        wall_temperature_time_span_s = (
            float(wall_temperature_time_s[-1] - wall_temperature_time_s[0])
            if wall_temperature_sample_count is not None
            else None
        )
        peak_surface_temperature_time_s = _peak_time_for_series(
            wall_temperature_time_s,
            wall_temperature_surface_k,
        )
        peak_backface_temperature_time_s = _peak_time_for_series(
            wall_temperature_time_s,
            wall_temperature_backface_k,
        )
        surface_temperature_rise_k = (
            float(max(wall_temperature_surface_k) - wall_temperature_surface_k[0])
            if (
                wall_temperature_sample_count is not None
                and len(wall_temperature_surface_k) >= 2
            )
            else None
        )
        backface_temperature_rise_k = (
            float(max(wall_temperature_backface_k) - wall_temperature_backface_k[0])
            if (
                wall_temperature_sample_count is not None
                and len(wall_temperature_backface_k) >= 2
            )
            else None
        )

        in_depth_sensor_count = (
            len(in_depth_sensor_depths_m) if in_depth_sensor_depths_m else None
        )
        in_depth_profile_sample_count = (
            max((len(row) for row in in_depth_temperature_profiles_k), default=0) or None
        )
        in_depth_max_depth_m = (
            max(in_depth_sensor_depths_m) if in_depth_sensor_depths_m else None
        )
        in_depth_peak_temperature_k: float | None = None
        in_depth_peak_temperature_time_s: float | None = None
        in_depth_peak_temperature_depth_m: float | None = None
        for depth_index, profile in enumerate(in_depth_temperature_profiles_k):
            if not profile:
                continue
            for sample_index, sample in enumerate(profile):
                if in_depth_peak_temperature_k is None or sample > in_depth_peak_temperature_k:
                    in_depth_peak_temperature_k = float(sample)
                    in_depth_peak_temperature_depth_m = (
                        float(in_depth_sensor_depths_m[depth_index])
                        if depth_index < len(in_depth_sensor_depths_m)
                        else None
                    )
                    in_depth_peak_temperature_time_s = (
                        float(wall_temperature_time_s[sample_index])
                        if sample_index < len(wall_temperature_time_s)
                        else None
                    )

        in_depth_char_profile_available = bool(
            in_depth_char_final_profile or in_depth_char_fraction_profiles
        )
        in_depth_char_peak_fraction: float | None = None
        in_depth_char_peak_depth_m: float | None = None
        if in_depth_char_final_profile and in_depth_sensor_depths_m:
            bounded_length = min(
                len(in_depth_char_final_profile),
                len(in_depth_sensor_depths_m),
            )
            if bounded_length > 0:
                max_index = max(
                    range(bounded_length),
                    key=lambda idx: in_depth_char_final_profile[idx],
                )
                in_depth_char_peak_fraction = float(in_depth_char_final_profile[max_index])
                in_depth_char_peak_depth_m = float(in_depth_sensor_depths_m[max_index])
        elif in_depth_char_fraction_profiles and in_depth_sensor_depths_m:
            for depth_index, profile in enumerate(in_depth_char_fraction_profiles):
                if not profile:
                    continue
                local_peak = max(profile)
                if (
                    in_depth_char_peak_fraction is None
                    or local_peak > in_depth_char_peak_fraction
                ):
                    in_depth_char_peak_fraction = float(local_peak)
                    in_depth_char_peak_depth_m = (
                        float(in_depth_sensor_depths_m[depth_index])
                        if depth_index < len(in_depth_sensor_depths_m)
                        else None
                    )
        warnings.extend(entry_tps_record.warnings)
        return EntryTPSEvidenceResponse(
            uq_mode=uq_mode,
            uq_thickness_factor=_uq_margin_factor(uq_mode),
            selected_architecture=selected_architecture,
            selected_concept=selected_concept,
            fidelity_method=(
                str(tps_values.get("fidelity_method"))
                if isinstance(tps_values.get("fidelity_method"), str)
                else None
            ),
            fidelity_method_requested=(
                str(tps_values.get("fidelity_method_requested"))
                if isinstance(tps_values.get("fidelity_method_requested"), str)
                else None
            ),
            fidelity_rung=fidelity_rung,
            fidelity_label=(
                str(tps_values.get("fidelity_label"))
                if isinstance(tps_values.get("fidelity_label"), str)
                else None
            ),
            sizing_criterion=(
                str(tps_values.get("sizing_criterion"))
                if isinstance(tps_values.get("sizing_criterion"), str)
                else None
            ),
            available_fidelity_methods=[
                str(v)
                for v in (tps_values.get("available_fidelity_methods") or [])
                if isinstance(v, str)
            ],
            physics_claims=filtered_physics_claims,
            limitations=[
                str(v)
                for v in (tps_values.get("limitations") or [])
                if isinstance(v, str)
            ],
            deprecation_warnings=[
                str(v)
                for v in (tps_values.get("deprecation_warnings") or [])
                if isinstance(v, str)
            ],
            transient_thermal_response_available=(
                bool(tps_values.get("transient_thermal_response_available"))
                if tps_values.get("transient_thermal_response_available") is not None
                else None
            ),
            surface_boundary_model=(
                str(tps_values.get("surface_boundary_model"))
                if isinstance(tps_values.get("surface_boundary_model"), str)
                else None
            ),
            surface_emissivity=_to_float(tps_values.get("surface_emissivity")),
            selected_material=(
                str(tps_values.get("selected_material"))
                if isinstance(tps_values.get("selected_material"), str)
                else None
            ),
            selected_material_requested=(
                str(tps_values.get("selected_material_requested"))
                if isinstance(tps_values.get("selected_material_requested"), str)
                else None
            ),
            selected_material_evaluated=(
                str(tps_values.get("selected_material_evaluated"))
                if isinstance(tps_values.get("selected_material_evaluated"), str)
                else None
            ),
            required_inputs=[
                str(v)
                for v in (tps_values.get("required_inputs") or [])
                if isinstance(v, str)
            ],
            missing_inputs=[
                str(v)
                for v in (tps_values.get("missing_inputs") or [])
                if isinstance(v, str)
            ],
            external_adapter_name=(
                str(tps_values.get("external_adapter_name"))
                if isinstance(tps_values.get("external_adapter_name"), str)
                else None
            ),
            external_adapter_status=(
                str(tps_values.get("external_adapter_status"))
                if isinstance(tps_values.get("external_adapter_status"), str)
                else None
            ),
            external_required_outputs=[
                str(v)
                for v in (tps_values.get("external_required_outputs") or [])
                if isinstance(v, str)
            ],
            material_readiness=(
                dict(tps_values.get("material_readiness"))
                if isinstance(tps_values.get("material_readiness"), dict)
                else {}
            ),
            peak_heat_flux_w_m2=_to_float(tps_values.get("peak_heat_flux_w_m2")),
            total_heat_load_j_m2=_to_float(tps_values.get("total_heat_load_j_m2")),
            reference_diameter_m=_to_float(tps_values.get("reference_diameter_m")),
            entry_duration_s=_to_float(tps_values.get("entry_duration_s")),
            selected_trajectory_driver=(
                str(tps_values.get("selected_trajectory_driver"))
                if isinstance(tps_values.get("selected_trajectory_driver"), str)
                else None
            ),
            recommended_thickness_m=_to_float(tps_values.get("recommended_thickness_m")),
            estimated_tps_mass_kg=_to_float(tps_values.get("estimated_tps_mass_kg")),
            bondline_temperature_limit_k=_to_float(tps_values.get("bondline_temperature_limit_k")),
            payload_temperature_limit_k=_to_float(tps_values.get("payload_temperature_limit_k")),
            payload_temperature_limit_pass=(
                bool(tps_values.get("payload_temperature_limit_pass"))
                if tps_values.get("payload_temperature_limit_pass") is not None
                else None
            ),
            sizing_convergence=(
                dict(tps_values.get("sizing_convergence"))
                if isinstance(tps_values.get("sizing_convergence"), dict)
                else {}
            ),
            recession_model=(
                str(tps_values.get("recession_model"))
                if isinstance(tps_values.get("recession_model"), str)
                else None
            ),
            recession_threshold_k=_to_float(tps_values.get("recession_threshold_k")),
            recession_active_time_s=_to_float(tps_values.get("recession_active_time_s")),
            recession_depth_m=_to_float(tps_values.get("recession_depth_m")),
            recession_coupled_sizing=(
                bool(tps_values.get("recession_coupled_sizing"))
                if tps_values.get("recession_coupled_sizing") is not None
                else None
            ),
            recession_coupling_mode=(
                str(tps_values.get("recession_coupling_mode"))
                if isinstance(tps_values.get("recession_coupling_mode"), str)
                else None
            ),
            char_depth_m=(
                _to_float(tps_values.get("char_depth_m"))
                if char_state_allowed
                else None
            ),
            thermal_depth_basis=(
                str(tps_values.get("thermal_depth_basis"))
                if isinstance(tps_values.get("thermal_depth_basis"), str)
                else None
            ),
            effective_thermal_thickness_m=_to_float(
                tps_values.get("effective_thermal_thickness_m")
            ),
            remaining_thickness_m=_to_float(tps_values.get("remaining_thickness_m")),
            wall_temperature_time_s=wall_temperature_time_s,
            wall_temperature_surface_k=wall_temperature_surface_k,
            wall_temperature_backface_k=wall_temperature_backface_k,
            wall_temperature_sample_count=wall_temperature_sample_count,
            wall_temperature_time_span_s=wall_temperature_time_span_s,
            peak_surface_temperature_time_s=peak_surface_temperature_time_s,
            peak_backface_temperature_time_s=peak_backface_temperature_time_s,
            surface_temperature_rise_k=surface_temperature_rise_k,
            backface_temperature_rise_k=backface_temperature_rise_k,
            in_depth_sensor_depths_m=in_depth_sensor_depths_m,
            in_depth_temperature_profiles_k=in_depth_temperature_profiles_k,
            in_depth_sensor_count=in_depth_sensor_count,
            in_depth_profile_sample_count=in_depth_profile_sample_count,
            in_depth_max_depth_m=in_depth_max_depth_m,
            in_depth_peak_temperature_k=in_depth_peak_temperature_k,
            in_depth_peak_temperature_time_s=in_depth_peak_temperature_time_s,
            in_depth_peak_temperature_depth_m=in_depth_peak_temperature_depth_m,
            in_depth_char_fraction_profiles=in_depth_char_fraction_profiles,
            in_depth_char_final_profile=in_depth_char_final_profile,
            in_depth_char_profile_available=in_depth_char_profile_available,
            in_depth_char_peak_fraction=in_depth_char_peak_fraction,
            in_depth_char_peak_depth_m=in_depth_char_peak_depth_m,
            peak_surface_temperature_k=_to_float(tps_values.get("peak_surface_temperature_k")),
            surface_balance_converged=(
                bool(tps_values.get("surface_balance_converged"))
                if tps_values.get("surface_balance_converged") is not None
                else None
            ),
            max_surface_balance_residual_k=_to_float(
                tps_values.get("max_surface_balance_residual_k")
            ),
            max_surface_balance_iterations=(
                int(tps_values.get("max_surface_balance_iterations"))
                if isinstance(tps_values.get("max_surface_balance_iterations"), (int, float))
                else None
            ),
            pre_recession_peak_backface_temperature_k=_to_float(
                tps_values.get("pre_recession_peak_backface_temperature_k")
            ),
            peak_backface_temperature_k=_to_float(tps_values.get("peak_backface_temperature_k")),
            time_to_biology_limit_s=_to_float(tps_values.get("time_to_biology_limit_s")),
            candidates=rows,
            warnings=warnings,
        )

    entry_corridor_record = records.get("mission.entry_corridor")
    if entry_corridor_record is not None:
        corridor = entry_corridor_record.values
    else:
        corridor = _load_entry_corridor_for_concept(outputs_dir, selected_concept)
        if corridor is None:
            warnings.append("entry corridor evidence is unavailable for selected concept")
            corridor = {}
        else:
            warnings.append(
                "entry corridor evidence loaded from legacy outputs/entry_corridor.json fallback"
            )

    peak_heat_flux = _to_float(corridor.get("q_peak_W_m2"))
    total_heat_load = _to_float(corridor.get("Q_total_J_m2"))

    selected_mission = _find_mission_entry(mission, selected_architecture, selected_concept)
    diameter_m = _to_float((selected_mission or {}).get("diameter_m"))
    selected_material = _extract_selected_tps_material(selected_mission)

    rows = _build_tps_candidate_rows(
        total_heat_load_j_m2=total_heat_load,
        reference_diameter_m=diameter_m,
        uq_mode=uq_mode,
    )
    if any(row.state == "blocked" for row in rows):
        warnings.append(
            "one or more requested TPS candidates have missing catalogue properties "
            "(explicitly kept as open evidence states)"
        )

    return EntryTPSEvidenceResponse(
        uq_mode=uq_mode,
        uq_thickness_factor=_uq_margin_factor(uq_mode),
        selected_architecture=selected_architecture,
        selected_concept=selected_concept,
        fidelity_method=TPS_METHOD_ENGINEERING_CORRELATION,
        fidelity_method_requested=TPS_METHOD_ENGINEERING_CORRELATION,
        fidelity_rung="L0",
        fidelity_label="Engineering heat-load correlation (no thermal solve)",
        sizing_criterion="Closed-form heat-load recession plus residual and margin factors.",
        available_fidelity_methods=list(_ENTRY_TPS_FIDELITY_METHODS),
        physics_claims=["Order-of-magnitude TPS thickness and mass for trades."],
        limitations=[
            "No transient wall/backface temperature history.",
            "No decomposition/char state evolution.",
        ],
        selected_material=selected_material,
        peak_heat_flux_w_m2=peak_heat_flux,
        total_heat_load_j_m2=total_heat_load,
        reference_diameter_m=diameter_m,
        candidates=rows,
        warnings=warnings,
    )


def _load_entry_corridor_for_concept(
    outputs_dir: Path,
    concept: str,
) -> dict[str, Any] | None:
    path = outputs_dir / "entry_corridor.json"
    if not path.exists():
        return None
    try:
        payload = _load_json(path)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    concept_payload = payload.get(concept)
    return concept_payload if isinstance(concept_payload, dict) else None


def _extract_selected_tps_material(mission_entry: dict[str, Any] | None) -> str | None:
    if not isinstance(mission_entry, dict):
        return None
    reentry_kit = mission_entry.get("reentry_kit")
    if isinstance(reentry_kit, dict):
        forebody = reentry_kit.get("forebody")
        if isinstance(forebody, dict):
            material = forebody.get("tps_material")
            if isinstance(material, str) and material.strip():
                return material.strip()
    material = mission_entry.get("tps_material")
    if isinstance(material, str) and material.strip():
        return material.strip()
    return None


def _load_tps_catalogue_products() -> dict[str, dict[str, Any]]:
    path = Path("data/catalogue/tps/ablative_materials.yaml")
    if not path.exists():
        return {}
    try:
        payload = yaml.safe_load(path.read_text())
    except yaml.YAMLError:
        return {}
    if not isinstance(payload, dict):
        return {}
    products = payload.get("products")
    if not isinstance(products, list):
        return {}

    by_name: dict[str, dict[str, Any]] = {}
    for product in products:
        if not isinstance(product, dict):
            continue
        material = product.get("material")
        if isinstance(material, str) and material.strip():
            by_name[material.strip().upper()] = product
        model = product.get("model")
        if isinstance(model, str) and model.strip():
            by_name[model.strip().upper()] = product
    return by_name


def _build_tps_candidate_rows(
    total_heat_load_j_m2: float | None,
    reference_diameter_m: float | None,
    uq_mode: str,
) -> list[TPSCandidateRow]:
    catalogue = _load_tps_catalogue_products()
    requested = list(_TPS_MATERIAL_CANDIDATES)
    rows: list[TPSCandidateRow] = []
    area_m2 = None
    if reference_diameter_m is not None and reference_diameter_m > 0:
        area_m2 = math.pi * (reference_diameter_m * 0.5) ** 2
    uq_factor = _uq_margin_factor(uq_mode)

    for material in requested:
        product = catalogue.get(material.upper())
        if not isinstance(product, dict):
            rows.append(
                TPSCandidateRow(
                    material=material,
                    source="catalogue pending",
                    state="blocked",
                    note="Requested candidate not yet present in TPS catalogue.",
                )
            )
            continue

        performance = product.get("performance")
        perf = performance if isinstance(performance, dict) else {}
        density = _to_float(perf.get("density_kg_m3"))
        h_abl = _to_float(perf.get("H_abl_J_kg"))
        k_w_mk = _to_float(perf.get("k_W_mK"))
        min_gauge = _to_float(perf.get("min_gauge_m"))

        thickness_m = None
        mass_kg = None
        if (
            total_heat_load_j_m2 is not None
            and density is not None
            and h_abl is not None
            and density > 0
            and h_abl > 0
        ):
            thickness_m = total_heat_load_j_m2 / (density * h_abl)
            if min_gauge is not None:
                thickness_m = max(thickness_m, min_gauge)
            thickness_m *= 1.2
            thickness_m *= uq_factor
            if area_m2 is not None:
                mass_kg = thickness_m * area_m2 * density

        row_state = "evidence" if thickness_m is not None else "open"
        rows.append(
            TPSCandidateRow(
                material=material,
                source="data/catalogue/tps/ablative_materials.yaml",
                density_kg_m3=density,
                h_abl_j_kg=h_abl,
                k_w_mk=k_w_mk,
                min_gauge_m=min_gauge,
                recommended_thickness_mm=(thickness_m * 1000.0 if thickness_m is not None else None),
                estimated_mass_kg=mass_kg,
                state=row_state,
                note=(
                    f"{str(product.get('heritage') or '')} "
                    f"(UQ={uq_mode}, factor={uq_factor:.2f})"
                ).strip(),
            )
        )
    return rows
