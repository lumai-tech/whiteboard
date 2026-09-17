"""T3 recovery-package requirement synthesis for Hosted Demonstrator Return.

The adapter only compiles selected reviewed inputs and invokes the existing pure
reverse-projection kernel. It does not calculate entry/descent trajectories or
invent a containment probability, landing ellipse, or interface heading.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast

from analyses.astrodynamics.oed_descent import (
    RecoveryGeometryScreen,
    derive_recovery_geometry_screen,
    derive_recovery_linked_eip_envelope,
)
from process.platform.entry_descent_context import ResolvedEntryDescentContext
from schema.entry_descent import (
    NumericInterval,
    RecoveryRequirementLevel,
    RecoveryRequirementResult,
    RequirementQuantity,
)
from schema.oed import RecoveryAreaModel, RecoveryLinkedEipEnvelope


@dataclass(frozen=True)
class CompiledRecoveryRequirements:
    """The T3 typed requirement hierarchy plus exact reviewed geometry inputs."""

    result: RecoveryRequirementResult
    recovery_area: RecoveryAreaModel
    interface_boundary_domain: RecoveryLinkedEipEnvelope
    geometry_screen: RecoveryGeometryScreen | None


def compile_recovery_requirements(context: ResolvedEntryDescentContext) -> CompiledRecoveryRequirements:
    """Compile levels 1–5 from exactly one selected reviewed recovery package."""

    identity = context.context.identity
    area = context.recovery_inputs.recovery_area
    if area.area_id != identity.recovery_package_id:
        raise ValueError("immutable context recovery package does not match compiled recovery geometry")
    interface_domain = derive_recovery_linked_eip_envelope(area)
    geometry_screen: RecoveryGeometryScreen | None = None
    if area.status == "open":
        levels = _open_geometry_levels(context)
    elif (
        context.recovery_package.containment_criterion is None
        or context.recovery_package.interface_heading_policy is None
    ):
        levels = _incomplete_reviewed_geometry_levels(context)
    else:
        geometry_screen = derive_recovery_geometry_screen(
            area,
            retained_clearance_fraction=context.recovery_package.interface_heading_policy.retained_clearance_fraction,
        )
        levels = _reviewed_geometry_levels(context, interface_domain, geometry_screen)
    return CompiledRecoveryRequirements(
        result=RecoveryRequirementResult(identity=identity, levels=levels),
        recovery_area=area,
        interface_boundary_domain=interface_domain,
        geometry_screen=geometry_screen,
    )


def _reviewed_geometry_levels(
    context: ResolvedEntryDescentContext,
    interface_domain: RecoveryLinkedEipEnvelope,
    geometry_screen: RecoveryGeometryScreen,
) -> tuple[RecoveryRequirementLevel, ...]:
    area = context.recovery_inputs.recovery_area
    containment = context.recovery_package.containment_criterion
    heading_policy = context.recovery_package.interface_heading_policy
    assert area.target is not None
    assert area.eip_approach_heading_deg is not None
    assert area.eip_back_propagation_distance_min_m is not None
    assert area.eip_back_propagation_distance_max_m is not None
    if containment is None or heading_policy is None:
        raise ValueError("non-open reviewed recovery package lacks containment or interface-heading inputs")
    source_id = f"recovery-package:{area.area_id}"
    return (
        RecoveryRequirementLevel(
            level=1,
            name="recovery range boundary",
            state="available",
            source_ids=(source_id,),
            quantities=(
                _quantity(
                    "reverse-projection distance",
                    area.eip_back_propagation_distance_min_m,
                    area.eip_back_propagation_distance_max_m,
                    "m",
                    "declared recovery-package reverse-projection bounds",
                ),
                _quantity(
                    "reverse-approach heading",
                    area.eip_approach_heading_deg,
                    area.eip_approach_heading_deg,
                    "deg",
                    "declared recovery-package geographic approach direction",
                ),
            ),
            limitations=area.limitations,
        ),
        RecoveryRequirementLevel(
            level=2,
            name="permitted landing polygon and exclusions",
            state="available",
            source_ids=(source_id,),
            quantities=(
                _quantity(
                    "permitted polygon vertex count",
                    float(len(area.permitted_polygon)),
                    float(len(area.permitted_polygon)),
                    "count",
                    "exact vertices retained in compiled reviewed geometry",
                ),
                _quantity(
                    "exclusion polygon count",
                    float(len(area.exclusion_polygons)),
                    float(len(area.exclusion_polygons)),
                    "count",
                    "exact exclusion vertices retained in compiled reviewed geometry",
                ),
            ),
            limitations=area.limitations,
        ),
        RecoveryRequirementLevel(
            level=3,
            name="preferred recovery target",
            state="available",
            source_ids=(source_id,),
            quantities=(
                _quantity(
                    "target latitude",
                    area.target.latitude_deg,
                    area.target.latitude_deg,
                    "deg",
                    "declared target",
                ),
                _quantity(
                    "target longitude", area.target.longitude_deg, area.target.longitude_deg, "deg", "declared target"
                ),
            ),
            limitations=area.limitations,
        ),
        RecoveryRequirementLevel(
            level=4,
            name="landing containment criterion and required ellipse",
            state="available",
            source_ids=(source_id,),
            quantities=(
                _quantity(
                    "required contained population fraction",
                    containment.required_fraction,
                    containment.required_fraction,
                    "1",
                    containment.basis,
                ),
                _quantity(
                    "containment confidence level",
                    containment.confidence_level,
                    containment.confidence_level,
                    "1",
                    containment.confidence_method,
                ),
                _quantity(
                    "required circular landing-ellipse semi-axis",
                    geometry_screen.retained_clearance_m,
                    geometry_screen.retained_clearance_m,
                    "m",
                    heading_policy.basis,
                ),
            ),
        ),
        RecoveryRequirementLevel(
            level=5,
            name="permitted atmospheric-interface corridor",
            state="available",
            source_ids=(source_id,),
            quantities=(
                _quantity(
                    "interface altitude",
                    context.recovery_inputs.entry_interface.altitude_m,
                    context.recovery_inputs.entry_interface.altitude_m,
                    "m",
                    "declared descending atmospheric-interface event",
                ),
                _quantity(
                    "interface latitude boundary extent",
                    min(vertex.latitude_deg for vertex in interface_domain.vertices),
                    max(vertex.latitude_deg for vertex in interface_domain.vertices),
                    "deg",
                    "all retained reverse-projection boundary cases",
                ),
                _quantity(
                    "interface longitude boundary extent",
                    min(vertex.longitude_deg for vertex in interface_domain.vertices),
                    max(vertex.longitude_deg for vertex in interface_domain.vertices),
                    "deg",
                    "all retained reverse-projection boundary cases; exact vertices remain retained separately",
                ),
                _quantity(
                    "interface speed",
                    context.recovery_inputs.entry_vehicle.stability_envelope.minimum_speed_m_s,
                    context.recovery_inputs.entry_vehicle.stability_envelope.maximum_speed_m_s,
                    "m/s",
                    "declared passive-stability screening envelope",
                ),
                _quantity(
                    "interface flight-path angle",
                    context.recovery_inputs.entry_vehicle.stability_envelope.minimum_fpa_deg,
                    context.recovery_inputs.entry_vehicle.stability_envelope.maximum_fpa_deg,
                    "deg",
                    "declared passive-stability screening envelope",
                ),
                _quantity(
                    "interface ground-track heading",
                    geometry_screen.heading_lower_deg,
                    geometry_screen.heading_upper_deg,
                    "deg",
                    heading_policy.convention,
                ),
            ),
            limitations=interface_domain.limitations,
        ),
        RecoveryRequirementLevel(
            level=6,
            name="permitted post-burn state envelope",
            state="not_derived",
            blocked_reason="Post-burn state limits require accepted Q1 states and Q2 interface sensitivity in T7.",
        ),
    )


def _open_geometry_levels(context: ResolvedEntryDescentContext) -> tuple[RecoveryRequirementLevel, ...]:
    package_id = context.context.identity.recovery_package_id
    reason = f"Selected recovery package {package_id} has open geometry."
    return tuple(
        RecoveryRequirementLevel(
            level=cast("Literal[1, 2, 3, 4, 5, 6]", level),
            name=name,
            state="not_derived" if level == 6 else "blocked",
            blocked_reason=(
                "Post-burn state limits require accepted Q1 states and Q2 interface sensitivity in T7."
                if level == 6
                else reason
            ),
        )
        for level, name in enumerate(
            (
                "recovery range boundary",
                "permitted landing polygon and exclusions",
                "preferred recovery target",
                "landing containment criterion and required ellipse",
                "permitted atmospheric-interface corridor",
                "permitted post-burn state envelope",
            ),
            start=1,
        )
    )


def _incomplete_reviewed_geometry_levels(
    context: ResolvedEntryDescentContext,
) -> tuple[RecoveryRequirementLevel, ...]:
    area = context.recovery_inputs.recovery_area
    assert area.target is not None
    source_id = f"recovery-package:{area.area_id}"
    missing = []
    if context.recovery_package.containment_criterion is None:
        missing.append("containment population criterion")
    if context.recovery_package.interface_heading_policy is None:
        missing.append("interface-heading policy")
    reason = f"Selected reviewed recovery package lacks {', '.join(missing)}."
    return (
        RecoveryRequirementLevel(
            level=1,
            name="recovery range boundary",
            state="available",
            source_ids=(source_id,),
            quantities=(_quantity("declared geometry present", 1.0, 1.0, "1", area.source),),
        ),
        RecoveryRequirementLevel(
            level=2,
            name="permitted landing polygon and exclusions",
            state="available",
            source_ids=(source_id,),
            quantities=(_quantity("declared geometry present", 1.0, 1.0, "1", area.source),),
        ),
        RecoveryRequirementLevel(
            level=3,
            name="preferred recovery target",
            state="available",
            source_ids=(source_id,),
            quantities=(
                _quantity("target latitude", area.target.latitude_deg, area.target.latitude_deg, "deg", area.source),
            ),
        ),
        RecoveryRequirementLevel(
            level=4,
            name="landing containment criterion and required ellipse",
            state="blocked",
            blocked_reason=reason,
        ),
        RecoveryRequirementLevel(
            level=5,
            name="permitted atmospheric-interface corridor",
            state="blocked",
            blocked_reason=reason,
        ),
        RecoveryRequirementLevel(
            level=6,
            name="permitted post-burn state envelope",
            state="not_derived",
            blocked_reason="Post-burn state limits require accepted Q1 states and Q2 interface sensitivity in T7.",
        ),
    )


def _quantity(label: str, lower: float, upper: float, unit: str, confidence_basis: str) -> RequirementQuantity:
    return RequirementQuantity(
        label=label,
        requirement_kind="required",
        interval=NumericInterval(lower=lower, upper=upper, unit=unit),
        confidence_basis=confidence_basis,
    )
