"""T6 schema/provenance adapter for shared Entry & Descent TPS response."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

from analyses.structures.entry_tps_population import (
    TPSMaterialProperties,
    TPSPopulationRequest,
    evaluate_tps_population,
)
from analyses.structures.tps_decomposition import parse_decomposing_material_model
from process.platform.entry_descent_context import ResolvedEntryDescentContext
from process.platform.entry_descent_population import CompiledEntryDescentPopulation
from schema.entry_descent import (
    EntryTPSCaseResult,
    EntryTPSResult,
    NumericInterval,
    TPSLineageEvidence,
    TPSPopulationDecisionEvidence,
)

_TPS_KINETICS_PATH = Path("data/catalogue/tps/l2_material_kinetics.yaml")
_TPS_MATERIAL_PATH = Path("data/catalogue/tps/ablative_materials.yaml")
_SOURCE_RECORD_PREFIX = "entry_descent_population"


@dataclass(frozen=True)
class CompiledEntryTPSResponse:
    """Pre-materialisation body-scoped TPS response for the T8 atomic join."""

    result: EntryTPSResult
    profile_id: str
    protected_area_basis: str
    allocation_basis: str
    limitations: tuple[str, ...]


def compile_entry_tps_response(
    context: ResolvedEntryDescentContext,
    population: CompiledEntryDescentPopulation,
    *,
    root: Path | str = ".",
) -> CompiledEntryTPSResponse:
    """Adapt reviewed inputs to the pure shared TPS evaluator without deriving physics."""

    if population.result.identity != context.context.identity:
        raise ValueError("T6 population must share the exact immutable run identity")
    profile = context.recovery_inputs.tps_response
    source_record_id = f"{_SOURCE_RECORD_PREFIX}:{context.context.identity.body_id}"
    if population.result.state not in {"available", "preliminary"} or population.result.cases is None:
        return _blocked(
            context,
            source_record_id,
            _payload_digest(population.result),
            "T5 has no complete dispersed population to supply TPS histories.",
        )
    if population.result.cases.storage != "inline":
        return _blocked(
            context,
            source_record_id,
            _payload_digest(population.result),
            "T5 cases are content-addressed but unavailable to the pre-materialisation TPS adapter.",
        )
    root_path = Path(root)
    try:
        material_payload = _material_payload(root_path, profile.selected_material_id)
        kinetics_payload = _kinetics_payload(root_path, profile.selected_material_id)
        material = _material_properties(material_payload)
    except ValueError as error:
        return _blocked(
            context,
            source_record_id,
            _payload_digest(population.result),
            f"TPS material input is unavailable or invalid: {error}",
        )
    try:
        decomposing_material = parse_decomposing_material_model(kinetics_payload)
    except ValueError:
        decomposing_material = None
    protected_area_m2 = math.pi * (context.recovery_inputs.entry_vehicle.reference_diameter_m / 2.0) ** 2
    evaluation = evaluate_tps_population(
        TPSPopulationRequest(
            cases=population.result.cases.cases,
            requested_method=profile.requested_method,
            material=material,
            decomposing_material=decomposing_material,
            reference_diameter_m=context.recovery_inputs.entry_vehicle.reference_diameter_m,
            protected_area_m2=protected_area_m2,
            allocated_tps_mass_kg=profile.allocated_tps_mass_kg,
            initial_temperature_k=profile.initial_temperature_k,
            initial_thickness_m=profile.initial_thickness_m,
            min_thickness_m=profile.min_thickness_m,
            max_thickness_m=profile.max_thickness_m,
            temperature_tolerance_k=profile.temperature_tolerance_k,
            thickness_tolerance_m=profile.thickness_tolerance_m,
            max_iterations=profile.max_iterations,
        )
    )
    decision_evidence = (
        _decision_evidence(evaluation.per_case, population) if evaluation.blocked_reason is None else None
    )
    return CompiledEntryTPSResponse(
        result=EntryTPSResult(
            identity=context.context.identity,
            state="preliminary" if evaluation.blocked_reason is None else "blocked",
            source_entry_record_id=source_record_id,
            source_entry_digest=_payload_digest(population.result),
            aerothermal_history_digest=_history_digest(population.result.cases.cases),
            requested_method=evaluation.requested_method,
            effective_method=evaluation.effective_method,
            fidelity_rung=evaluation.fidelity_rung,
            selected_material_id=profile.selected_material_id,
            material_catalogue_digest=_digest_file(root_path / _TPS_MATERIAL_PATH),
            attempted_history_count=len(evaluation.per_case),
            evaluated_count=evaluation.evaluated_count,
            ineligible_count=evaluation.ineligible_count,
            failed_count=evaluation.failed_count,
            per_case=evaluation.per_case,
            governing_case_ids=evaluation.governing_case_ids,
            required_tps_envelope=evaluation.required_tps_envelope,
            decision_evidence=decision_evidence,
            blocked_reason=evaluation.blocked_reason,
        ),
        profile_id=profile.profile_id,
        protected_area_basis=profile.protected_area_basis,
        allocation_basis=profile.allocation_basis,
        limitations=profile.limitations,
    )


def _blocked(
    context: ResolvedEntryDescentContext,
    source_record_id: str,
    source_entry_digest: str,
    reason: str,
) -> CompiledEntryTPSResponse:
    profile = context.recovery_inputs.tps_response
    return CompiledEntryTPSResponse(
        result=EntryTPSResult(
            identity=context.context.identity,
            state="blocked",
            source_entry_record_id=source_record_id,
            source_entry_digest=source_entry_digest,
            aerothermal_history_digest=source_entry_digest,
            requested_method=profile.requested_method,
            effective_method=profile.requested_method,
            fidelity_rung="L3" if profile.requested_method == "cma_charring" else "L0",
            selected_material_id=profile.selected_material_id,
            material_catalogue_digest=_dependency_digest(context, "tps_material_catalogue"),
            attempted_history_count=0,
            evaluated_count=0,
            ineligible_count=0,
            failed_count=0,
            blocked_reason=reason,
        ),
        profile_id=profile.profile_id,
        protected_area_basis=profile.protected_area_basis,
        allocation_basis=profile.allocation_basis,
        limitations=profile.limitations,
    )


def _material_payload(root: Path, material_id: str) -> dict[str, Any]:
    payload = _load_mapping(root / _TPS_MATERIAL_PATH)
    products = payload.get("products")
    if not isinstance(products, list):
        raise ValueError("TPS material catalogue products must be a list")
    matches = [
        product
        for product in products
        if isinstance(product, dict) and str(product.get("tag", "")).lower() == material_id.lower()
    ]
    if len(matches) != 1:
        raise ValueError(f"TPS material profile references unknown or ambiguous material: {material_id}")
    return matches[0]


def _kinetics_payload(root: Path, material_id: str) -> dict[str, Any]:
    payload = _load_mapping(root / _TPS_KINETICS_PATH)
    materials = payload.get("materials")
    if not isinstance(materials, dict):
        return {}
    value = materials.get(material_id.upper())
    return value if isinstance(value, dict) else {}


def _material_properties(payload: dict[str, Any]) -> TPSMaterialProperties:
    performance = payload.get("performance")
    if not isinstance(performance, dict):
        raise ValueError("selected TPS material lacks performance properties")
    return TPSMaterialProperties(
        density_kg_m3=_positive(performance, "density_kg_m3"),
        conductivity_w_mk=_positive(performance, "k_W_mK"),
        specific_heat_j_kgk=_positive(performance, "cp_J_kgK"),
        ablation_enthalpy_j_kg=_positive(performance, "H_abl_J_kg"),
        emissivity=_positive(performance, "emissivity"),
        bondline_allowable_temperature_k=_positive(performance, "bondline_allowable_temperature_k"),
    )


def _positive(payload: dict[str, Any], key: str) -> float:
    value = payload.get(key)
    if not isinstance(value, int | float) or value <= 0.0:
        raise ValueError(f"selected TPS material has invalid {key}")
    return float(value)


def _load_mapping(path: Path) -> dict[str, Any]:
    payload = yaml.safe_load(path.read_text())
    if not isinstance(payload, dict):
        raise ValueError(f"TPS catalogue must be a mapping: {path}")
    return payload


def _digest_file(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _dependency_digest(context: ResolvedEntryDescentContext, name: str) -> str:
    matches = [item.digest for item in context.context.identity.dependency_digests if item.name == name]
    if len(matches) != 1:
        raise ValueError(f"T6 immutable context lacks exactly one {name} digest")
    return matches[0]


def _payload_digest(value: object) -> str:
    return sha256(
        json.dumps(value.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode()  # type: ignore[attr-defined]
    ).hexdigest()


def _history_digest(cases: tuple[object, ...]) -> str:
    histories = [
        case.aerothermal_history.model_dump(mode="json")  # type: ignore[attr-defined]
        for case in cases
        if case.aerothermal_history is not None  # type: ignore[attr-defined]
    ]
    return sha256(json.dumps(histories, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _decision_evidence(
    per_case: tuple[EntryTPSCaseResult, ...], population: CompiledEntryDescentPopulation
) -> TPSPopulationDecisionEvidence:
    """Retain response provenance and ranges from shared evaluator outputs only."""

    cases = population.result.cases
    if cases is None:
        raise ValueError("T6 decision evidence requires retained dispersed cases")
    histories = {
        case.aerothermal_history.lineage_id: case.aerothermal_history
        for case in cases.cases
        if case.aerothermal_history is not None
    }
    evaluated = [case for case in per_case if case.state == "evaluated"]
    if not evaluated:
        raise ValueError("T6 cannot publish decision evidence without evaluated TPS lineages")
    peak_fluxes = [case.peak_heat_flux_w_m2 for case in evaluated]
    heat_loads = [case.integrated_heat_load_j_m2 for case in evaluated]
    if any(value is None for value in peak_fluxes + heat_loads):
        raise ValueError("evaluated TPS lineages require complete thermal ranges")
    lineage_responses: list[TPSLineageEvidence] = []
    for case in evaluated:
        history = histories.get(case.lineage_id)
        if history is None:
            raise ValueError("evaluated TPS lineage is missing its lossless aerothermal history")
        lineage_responses.append(
            TPSLineageEvidence(
                lineage_id=case.lineage_id,
                aerothermal_history_ref=f"entry_descent_population:{case.lineage_id}",
                aerothermal_history_digest=_payload_digest(history),
                response_ref=f"entry_tps_response:{case.lineage_id}",
                response_digest=_payload_digest(case),
                response_state="evaluated",
            )
        )
    return TPSPopulationDecisionEvidence(
        peak_heat_flux_w_m2=NumericInterval(
            lower=min(float(value) for value in peak_fluxes),
            upper=max(float(value) for value in peak_fluxes),
            unit="W/m^2",
        ),
        integrated_heat_load_j_m2=NumericInterval(
            lower=min(float(value) for value in heat_loads),
            upper=max(float(value) for value in heat_loads),
            unit="J/m^2",
        ),
        lineage_responses=tuple(lineage_responses),
    )
