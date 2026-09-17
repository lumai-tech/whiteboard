"""Deterministic synthetic site × vehicle landing-targeting campaign kernel.

The campaign is intentionally separate from normal scenario execution.  It
uses catalogue limits and synthetic phasing to compare geometry under a fixed
P3/P4/P5 method; it makes no launch-service, guidance or recovery-authority
claim.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict

from analyses.astrodynamics.oed_access import propagate_two_body, reconstruct_insertion_orbit
from analyses.astrodynamics.oed_targeting import (
    LandingTargetingContext,
    LandingTargetingSelection,
    target_landing_state_vector,
)
from schema.oed import (
    BurnExecutionModel,
    CartesianState,
    InsertionOrbit,
    LaunchInsertionEnvelope,
    StateVectorTargetingRequest,
    SyntheticTargetingCampaignCell,
)

_AXES = ("minimum", "nominal", "maximum")
_MODEL_VERSIONS = (
    "oed-f1-landing-targeting-campaign-v1",
    "oed-p3-finite-burn-v2",
    "oed-p4-geographic-entry-v2",
    "oed-p5-parachute-descent-v1",
)
_LIMITATIONS = (
    "Synthetic catalogue-cell phasing is an analysis variable, not a provider separation target or launch window.",
    "The selected point minimises deterministic P5 touchdown-to-target miss; it is not a containment "
    "probability or guidance solution.",
)


def campaign_axis_points(
    minimum: float, nominal: float, maximum: float
) -> tuple[tuple[str, float], ...]:
    """Return distinct labelled product limits, preferring the nominal label.

    A fixed catalogue value (for example Bandwagon's 45° inclination) is one
    physical cell, not three coincident cells with fabricated distinctions.
    """
    labelled = (("minimum", minimum), ("nominal", nominal), ("maximum", maximum))
    values: list[tuple[str, float]] = []
    for axis in _AXES:
        value = next(value for candidate_axis, value in labelled if candidate_axis == axis)
        existing = next((index for index, (_, known) in enumerate(values) if known == value), None)
        if existing is None:
            values.append((axis, value))
        elif axis == "nominal":
            values[existing] = (axis, value)
    return tuple(values)


def derive_campaign_initial_state(
    *,
    template_request: StateVectorTargetingRequest,
    altitude_km: float,
    inclination_deg: float,
    synthetic_raan_deg: float,
    reference_radius_m: float,
) -> CartesianState:
    """Derive one repeatable J2000 state from a labelled catalogue cell."""
    template_orbit = reconstruct_insertion_orbit(template_request.initial_state)
    orbit = InsertionOrbit(
        epoch_utc=template_request.initial_state.epoch_utc,
        semi_major_axis_m=reference_radius_m + altitude_km * 1_000.0,
        eccentricity=template_orbit.eccentricity,
        inclination_deg=inclination_deg,
        raan_deg=synthetic_raan_deg,
        argument_of_perigee_deg=template_orbit.argument_of_perigee_deg,
        true_anomaly_deg=template_orbit.true_anomaly_deg,
    )
    return propagate_two_body(orbit, orbit.epoch_utc)


def screen_campaign_cell(
    *,
    campaign_version: str,
    recovery_site_id: str,
    launch_envelope: LaunchInsertionEnvelope,
    altitude_axis: str,
    inclination_axis: str,
    altitude_km: float,
    inclination_deg: float,
    synthetic_raan_deg: float,
    template_request: StateVectorTargetingRequest,
    burn_execution: BurnExecutionModel,
    context: LandingTargetingContext,
    reference_radius_m: float,
    local_delta_v_pointing_refinement: bool = True,
) -> SyntheticTargetingCampaignCell:
    """Evaluate one isolated site/product/cell/phasing landing search."""
    if recovery_site_id != template_request.recovery_site_id:
        raise ValueError("campaign recovery_site_id must match its targeting request")
    initial_state = derive_campaign_initial_state(
        template_request=template_request,
        altitude_km=altitude_km,
        inclination_deg=inclination_deg,
        synthetic_raan_deg=synthetic_raan_deg,
        reference_radius_m=reference_radius_m,
    )
    controls = template_request.controls
    if not local_delta_v_pointing_refinement:
        controls = controls.model_copy(
            update={
                "landing_refinement_delta_v_spacing_m_s": None,
                "landing_refinement_pointing_spacing_deg": None,
            }
        )
    request = template_request.model_copy(update={"initial_state": initial_state, "controls": controls})
    selection = target_landing_state_vector(
        request=request,
        burn_execution=burn_execution,
        coarse_epoch_spacing_s=request.controls.coarse_epoch_spacing_s,
        context=context,
    )
    return SyntheticTargetingCampaignCell(
        campaign_version=campaign_version,
        recovery_site_id=recovery_site_id,
        launch_envelope=launch_envelope,
        altitude_axis=altitude_axis,
        inclination_axis=inclination_axis,
        altitude_km=altitude_km,
        inclination_deg=inclination_deg,
        synthetic_raan_deg=synthetic_raan_deg,
        initial_state=initial_state,
        coarse_epoch_spacing_s=request.controls.coarse_epoch_spacing_s,
        refinement_epoch_spacing_s=request.controls.refinement_epoch_spacing_s,
        local_delta_v_pointing_refinement=local_delta_v_pointing_refinement,
        commanded_delta_v_m_s=request.controls.commanded_delta_v_m_s,
        in_plane_pointing_offset_deg=request.controls.in_plane_pointing_offset_deg,
        attempted_candidate_count=selection.attempted_candidate_count,
        p3_admissible_candidate_count=selection.p3_admissible_candidate_count,
        p4_attempted_candidate_count=selection.p4_attempted_candidate_count,
        p5_touchdown_candidate_count=selection.p5_touchdown_candidate_count,
        outcome=_campaign_outcome(selection),
        selected_candidate=selection.selected_candidate,
        input_sha256=_cell_input_hash(
            campaign_version=campaign_version,
            launch_envelope=launch_envelope,
            altitude_axis=altitude_axis,
            inclination_axis=inclination_axis,
            altitude_km=altitude_km,
            inclination_deg=inclination_deg,
            synthetic_raan_deg=synthetic_raan_deg,
            request=request,
            context=context,
        ),
        model_versions=_MODEL_VERSIONS,
        limitations=_LIMITATIONS,
    )


def _campaign_outcome(selection: LandingTargetingSelection) -> str:
    if selection.p3_admissible_candidate_count == 0:
        return "no_p3_opportunity"
    if selection.selected_candidate is None:
        return "no_touchdown_solution"
    if selection.selected_candidate.touchdown_inside_permitted_area:
        return "inside_preliminary_polygon"
    if (selection.selected_candidate.touchdown_target_miss_m or float("inf")) <= 200_000.0:
        return "within_200_km_screening_gate"
    return "target_miss"


def _cell_input_hash(**values: object) -> str:
    """Hash all material immutable inputs used to form a cell result."""
    serialised = {
        key: value.model_dump(mode="json") if hasattr(value, "model_dump") else asdict(value)
        if hasattr(value, "__dataclass_fields__")
        else value
        for key, value in values.items()
    }
    return hashlib.sha256(
        json.dumps(serialised, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


__all__ = [
    "campaign_axis_points",
    "derive_campaign_initial_state",
    "screen_campaign_cell",
]
