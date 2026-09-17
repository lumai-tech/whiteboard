"""Pure, body-agnostic TPS population evaluation for Entry & Descent."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal, cast

from analyses.structures.entry_tps_fidelity import (
    TPS_METHOD_CMA_CHARRING,
    TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY,
    TPS_METHOD_DEC_BRAUN_DECOMPOSING,
    TPS_METHOD_ENGINEERING_CORRELATION,
    TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC,
    estimate_tps_sizing,
    resolve_tps_method,
    size_decomposing_plus_recession_to_bondline_limit,
    size_insulation_plus_recession_to_bondline_limit,
    tps_method_metadata,
)
from analyses.structures.tps_decomposition import DecomposingMaterialModel
from schema.entry_descent import EntryDescentDispersedCase, EntryTPSCaseResult, TPSEnvelope


@dataclass(frozen=True)
class TPSMaterialProperties:
    """Catalogue-derived material inputs, passed to the solver without defaults."""

    density_kg_m3: float
    conductivity_w_mk: float
    specific_heat_j_kgk: float
    ablation_enthalpy_j_kg: float
    emissivity: float
    bondline_allowable_temperature_k: float


@dataclass(frozen=True)
class TPSPopulationRequest:
    """Typed inputs for a generic population response; this owns no catalogue I/O."""

    cases: tuple[EntryDescentDispersedCase, ...]
    requested_method: str
    material: TPSMaterialProperties
    decomposing_material: DecomposingMaterialModel | None
    reference_diameter_m: float
    protected_area_m2: float
    allocated_tps_mass_kg: float
    initial_temperature_k: float
    initial_thickness_m: float
    min_thickness_m: float
    max_thickness_m: float
    temperature_tolerance_k: float
    thickness_tolerance_m: float
    max_iterations: int


@dataclass(frozen=True)
class TPSPopulationEvaluation:
    requested_method: str
    effective_method: str
    fidelity_rung: Literal["L0", "L1", "L2", "L3"]
    per_case: tuple[EntryTPSCaseResult, ...]
    evaluated_count: int
    ineligible_count: int
    failed_count: int
    governing_case_ids: dict[Literal["peak_flux", "heat_load", "thickness", "mass"], str]
    required_tps_envelope: TPSEnvelope | None
    blocked_reason: str | None


def evaluate_tps_population(request: TPSPopulationRequest) -> TPSPopulationEvaluation:
    """Evaluate every retained thermal history before forming a TPS requirement.

    The returned envelope is withheld whenever an otherwise thermally valid case
    cannot produce a converged in-depth sizing response. Cases without a retained
    lossless history are accounted as ineligible rather than assigned zero heat.
    """

    _validate_request(request)
    resolution = resolve_tps_method(request.requested_method)
    metadata = tps_method_metadata(resolution.effective_method)
    if resolution.effective_method == TPS_METHOD_CMA_CHARRING:
        return _external_l3_block(request, resolution.requested_method, metadata.fidelity_rung)

    results: list[EntryTPSCaseResult] = []
    for case in request.cases:
        history = case.aerothermal_history
        if history is None:
            results.append(
                EntryTPSCaseResult(
                    lineage_id=case.case_id,
                    state="ineligible",
                    blocked_or_failure_reason=(
                        "No lossless aerothermal history was reached: " + case.terminal_reason
                    ),
                )
            )
            continue
        if history.storage != "inline":
            results.append(
                EntryTPSCaseResult(
                    lineage_id=case.case_id,
                    state="failed",
                    blocked_or_failure_reason=(
                        "Lossless aerothermal history is content-addressed but its payload is not "
                        "available to the pre-materialisation TPS evaluator."
                    ),
                )
            )
            continue
        try:
            thickness_m = _size_history(request, history.time_s, history.heating_rate_w_m2, resolution.effective_method)
        except (ArithmeticError, ValueError) as error:
            results.append(
                EntryTPSCaseResult(
                    lineage_id=case.case_id,
                    state="failed",
                    blocked_or_failure_reason=f"TPS solver failed: {error}",
                )
            )
            continue
        if thickness_m is None:
            results.append(
                EntryTPSCaseResult(
                    lineage_id=case.case_id,
                    state="failed",
                    blocked_or_failure_reason="TPS sizing did not converge within the declared thickness bracket.",
                )
            )
            continue
        results.append(
            EntryTPSCaseResult(
                lineage_id=case.case_id,
                state="evaluated",
                peak_heat_flux_w_m2=history.peak_heat_flux_w_m2,
                integrated_heat_load_j_m2=history.integrated_heat_load_j_m2,
                required_total_thickness_m=thickness_m,
                estimated_mass_kg=thickness_m * request.protected_area_m2 * request.material.density_kg_m3,
            )
        )

    per_case = tuple(results)
    evaluated = tuple(case for case in per_case if case.state == "evaluated")
    failed = sum(case.state == "failed" for case in per_case)
    ineligible = sum(case.state == "ineligible" for case in per_case)
    if failed:
        return TPSPopulationEvaluation(
            requested_method=resolution.requested_method,
            effective_method=resolution.effective_method,
            fidelity_rung=cast("Literal['L0', 'L1', 'L2', 'L3']", metadata.fidelity_rung),
            per_case=per_case,
            evaluated_count=len(evaluated),
            ineligible_count=ineligible,
            failed_count=failed,
            governing_case_ids={},
            required_tps_envelope=None,
            blocked_reason=(
                "At least one thermally valid dispersed case failed TPS evaluation; "
                "no population envelope is claimed."
            ),
        )
    if not evaluated:
        return TPSPopulationEvaluation(
            requested_method=resolution.requested_method,
            effective_method=resolution.effective_method,
            fidelity_rung=cast("Literal['L0', 'L1', 'L2', 'L3']", metadata.fidelity_rung),
            per_case=per_case,
            evaluated_count=0,
            ineligible_count=ineligible,
            failed_count=0,
            governing_case_ids={},
            required_tps_envelope=None,
            blocked_reason="No retained dispersed case supplied a lossless aerothermal history for TPS evaluation.",
        )
    governing = max(evaluated, key=lambda case: _required_value(case.required_total_thickness_m))
    mass_kg = _required_value(governing.estimated_mass_kg)
    allocation_state: Literal["within_allocation", "mass_envelope_reanalysis_required"] = (
        "within_allocation"
        if mass_kg <= request.allocated_tps_mass_kg
        else "mass_envelope_reanalysis_required"
    )
    return TPSPopulationEvaluation(
        requested_method=resolution.requested_method,
        effective_method=resolution.effective_method,
        fidelity_rung=cast("Literal['L0', 'L1', 'L2', 'L3']", metadata.fidelity_rung),
        per_case=per_case,
        evaluated_count=len(evaluated),
        ineligible_count=ineligible,
        failed_count=0,
        governing_case_ids={
            "peak_flux": max(evaluated, key=lambda case: _required_value(case.peak_heat_flux_w_m2)).lineage_id,
            "heat_load": max(evaluated, key=lambda case: _required_value(case.integrated_heat_load_j_m2)).lineage_id,
            "thickness": governing.lineage_id,
            "mass": max(evaluated, key=lambda case: _required_value(case.estimated_mass_kg)).lineage_id,
        },
        required_tps_envelope=TPSEnvelope(
            thickness_m=_required_value(governing.required_total_thickness_m),
            protected_area_m2=request.protected_area_m2,
            mass_kg=mass_kg,
            allocated_tps_mass_kg=request.allocated_tps_mass_kg,
            allocation_state=allocation_state,
        ),
        blocked_reason=None,
    )


def _size_history(
    request: TPSPopulationRequest,
    time_s: tuple[float, ...],
    heating_rate_w_m2: tuple[float, ...],
    method: str,
) -> float | None:
    material = request.material
    if method in {TPS_METHOD_ENGINEERING_CORRELATION, TPS_METHOD_ENGINEERING_PENETRATION_HEURISTIC}:
        estimate = estimate_tps_sizing(
            method=method,
            total_heat_load_j_m2=_integrate_heat_load(time_s, heating_rate_w_m2),
            peak_heat_flux_w_m2=max(heating_rate_w_m2),
            entry_duration_s=time_s[-1] - time_s[0],
            reference_diameter_m=request.reference_diameter_m,
            density_kg_m3=material.density_kg_m3,
            h_abl_j_kg=material.ablation_enthalpy_j_kg,
            k_w_mk=material.conductivity_w_mk,
            cp_j_kgk=material.specific_heat_j_kgk,
            min_gauge_m=request.min_thickness_m,
            bondline_m=0.001,
            uq_factor=1.0,
        )
        return estimate.thickness_m
    if method == TPS_METHOD_CONDUCTION_CONSTANT_PROPERTY:
        sizing = size_insulation_plus_recession_to_bondline_limit(
            heating_rate_w_m2=heating_rate_w_m2,
            time_s=time_s,
            density_kg_m3=material.density_kg_m3,
            k_w_mk=material.conductivity_w_mk,
            cp_j_kgk=material.specific_heat_j_kgk,
            target_peak_backface_k=material.bondline_allowable_temperature_k,
            initial_thickness_m=request.initial_thickness_m,
            min_thickness_m=request.min_thickness_m,
            max_thickness_m=request.max_thickness_m,
            h_abl_j_kg=material.ablation_enthalpy_j_kg,
            initial_temperature_k=request.initial_temperature_k,
            surface_emissivity=material.emissivity,
            max_iterations=request.max_iterations,
            temperature_tolerance_k=request.temperature_tolerance_k,
            thickness_tolerance_m=request.thickness_tolerance_m,
        )
        return sizing.total_thickness_m if sizing.convergence.converged else None
    if method == TPS_METHOD_DEC_BRAUN_DECOMPOSING:
        if request.decomposing_material is None:
            raise ValueError("selected L2 material has no complete decomposing-solid kinetics")
        sizing = size_decomposing_plus_recession_to_bondline_limit(
            heating_rate_w_m2=heating_rate_w_m2,
            time_s=time_s,
            material=request.decomposing_material,
            target_peak_backface_k=request.decomposing_material.bondline_allowable_temperature_k,
            initial_thickness_m=request.initial_thickness_m,
            min_thickness_m=request.min_thickness_m,
            max_thickness_m=request.max_thickness_m,
            h_abl_j_kg=material.ablation_enthalpy_j_kg,
            initial_temperature_k=request.initial_temperature_k,
            max_iterations=request.max_iterations,
            temperature_tolerance_k=request.temperature_tolerance_k,
            thickness_tolerance_m=request.thickness_tolerance_m,
        )
        return sizing.total_thickness_m if sizing.convergence.converged else None
    raise ValueError(f"unsupported effective TPS method: {method}")


def _external_l3_block(
    request: TPSPopulationRequest,
    requested_method: str,
    fidelity_rung: str,
) -> TPSPopulationEvaluation:
    per_case = tuple(
        EntryTPSCaseResult(
            lineage_id=case.case_id,
            state="ineligible",
            blocked_or_failure_reason="L3 cma_charring requires an external solver adapter that is not configured.",
        )
        for case in request.cases
    )
    return TPSPopulationEvaluation(
        requested_method=requested_method,
        effective_method=TPS_METHOD_CMA_CHARRING,
        fidelity_rung=cast("Literal['L0', 'L1', 'L2', 'L3']", fidelity_rung),
        per_case=per_case,
        evaluated_count=0,
        ineligible_count=len(per_case),
        failed_count=0,
        governing_case_ids={},
        required_tps_envelope=None,
        blocked_reason="L3 cma_charring external solver adapter is not configured.",
    )


def _integrate_heat_load(time_s: tuple[float, ...], heating_rate_w_m2: tuple[float, ...]) -> float:
    return sum(
        0.5 * (left_flux + right_flux) * (right_time - left_time)
        for left_time, right_time, left_flux, right_flux in zip(
            time_s,
            time_s[1:],
            heating_rate_w_m2,
            heating_rate_w_m2[1:],
        )
    )


def _required_value(value: float | None) -> float:
    if value is None:
        raise ValueError("evaluated TPS case is missing a required numerical result")
    return value


def _validate_request(request: TPSPopulationRequest) -> None:
    if not request.cases:
        raise ValueError("TPS population evaluation requires retained dispersed cases")
    if request.reference_diameter_m <= 0.0 or request.protected_area_m2 <= 0.0:
        raise ValueError("TPS geometry must be positive")
    if request.allocated_tps_mass_kg <= 0.0:
        raise ValueError("TPS allocation must be positive")
    if not request.min_thickness_m <= request.initial_thickness_m <= request.max_thickness_m:
        raise ValueError("TPS thickness bounds must order min, initial, max")
    if any(
        not math.isfinite(value) or value <= 0.0
        for value in (
            request.initial_temperature_k,
            request.temperature_tolerance_k,
            request.thickness_tolerance_m,
        )
    ) or request.max_iterations < 1:
        raise ValueError("TPS solver controls must be finite and positive")
