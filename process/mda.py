"""Phase 18 / ARCH-02 — Generic segment walker MDA engine.

Per v4_upgrade/ARCHITECTURE.md §10.1: MDA is a dumb sequential walker.
Convergence is segment-internal (OnOrbit, Entry own their own loops).
Holistic analyses are called unconditionally on the AnalysisSet.

Phase 8 runtime consolidation: this is the canonical runtime path.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

from core.data import Data
from core.state import MissionState
from supply.registry import SupplyRegistry

if TYPE_CHECKING:
    from analyses.arch_evidence import ArchitectureEvidenceSet
    from analyses.base import (
        AnalysisSet,
        InsuranceResult,
        LaunchIntegrationResult,
        OperationsResult,
        RegulatoryResult,
    )
    from analyses.types import (
        MassPropertiesResult,            # Phase 24 / BUDGET-03
        PayloadThermalBudgetResult,      # Phase 24 / BUDGET-02
        PointingBudgetResult,            # Phase 24 / BUDGET-04
    )
    from core.mission import Mission
    from core.vehicle import Vehicle


@dataclass
class MissionResults:
    """v4 mission analysis result. Per ARCHITECTURE.md §10.1.

    Not frozen because segments is a Data open container that segments
    write to during MDA.run(). After MDA.run() returns the dataclass is
    treated as read-only by convention; downstream code (gate_readiness,
    export, app) never mutates segments.
    """
    tag: str
    architecture: str  # declared architecture key for compatibility serialisation
    segments: Data = field(default_factory=Data)
    regulatory: "RegulatoryResult | None" = None
    insurance: "InsuranceResult | None" = None
    operations: "OperationsResult | None" = None
    launch_integration: "LaunchIntegrationResult | None" = None
    arch_evidence: "ArchitectureEvidenceSet | None" = None  # Phase 19b / TRADES-01
    payload_thermal_budget: "PayloadThermalBudgetResult | None" = None  # Phase 24 / BUDGET-02
    mass_properties: "MassPropertiesResult | None" = None               # Phase 24 / BUDGET-03
    pointing_budget: "PointingBudgetResult | None" = None               # Phase 24 / BUDGET-04

    @property
    def landing_ellipse(self) -> "Data | None":
        """Recovery segment Data, or None if architecture has no Recovery."""
        val = self.segments.get("recovery")
        if val is None:
            return None
        return cast("Data", val)

    @property
    def physics_feasible(self) -> bool:
        """True if entry/stage_disposal_ride segment reports feasible.

        For architectures with no entry segment (e.g. Hosted IOD —
        NaturalDecay terminates the spacecraft, no controlled entry),
        physics_feasible defaults to True since feasibility is not a
        physics question for them.
        """
        entry = self.segments.get("entry") or self.segments.get("stage_disposal_ride")
        if entry is None:
            return True
        return bool(entry.get("feasible", False))


class MDA:
    """Generic mission analysis walker. Stateless — no instance state
    accumulates across run() calls. Per CONTEXT.md Decision 4."""

    def __init__(self, analyses: "AnalysisSet") -> None:
        self.analyses = analyses

    def run(
        self,
        vehicle: "Vehicle",
        mission: "Mission",
        registry: "SupplyRegistry | None",
        *,
        params_override: "dict[str, Any] | None" = None,
        methods_override: "dict[str, Any] | None" = None,
    ) -> MissionResults:
        """Walk the segment graph, then run holistic analyses.

        MissionState is created fresh per run() — never crosses Pool.map
        pickle boundary (Pitfall 1 in 18-RESEARCH.md).

        Keyword-only sweep overrides (Phase 18 / ARCH-04 parity):
          params_override   — passed to any segment.evaluate() that accepts it
                              (Entry, StageDisposalRide). Used by _run_single_v4
                              to inject sweep-axis values (diameter_m, struct_mass_frac,
                              velocity offset via pre-modified trajectory_class dict).
          methods_override  — passed to Entry/StageDisposalRide the same way.
          Other segments ignore these kwargs (their evaluate() doesn't declare them).
        """
        state = MissionState.initial(vehicle, mission.design_point)
        results = MissionResults(
            tag=mission.tag,
            architecture=mission.architecture,
        )

        # 1. Walk segments in order. Convergence is segment-internal.
        # Phase 18 parity fix: store each segment's results into state.segment_results
        # so that downstream segments (Entry, StageDisposalRide) can read OnOrbit
        # outputs as orbital_results without a direct interface coupling.
        for segment in mission.segments:
            # Thread sweep overrides to segments that accept them (Entry,
            # StageDisposalRide). Other segments' evaluate() only takes the 4
            # positional args — call them without kwargs.
            if params_override is not None or methods_override is not None:
                import inspect as _inspect  # noqa: PLC0415
                sig = _inspect.signature(segment.evaluate)
                extra: dict[str, Any] = {}
                if "params_override" in sig.parameters and params_override is not None:
                    extra["params_override"] = params_override
                if "methods_override" in sig.parameters and methods_override is not None:
                    extra["methods_override"] = methods_override
                seg_results, state = segment.evaluate(
                    vehicle, state, self.analyses, registry, **extra
                )
            else:
                seg_results, state = segment.evaluate(
                    vehicle, state, self.analyses, registry,
                )
            results.segments[segment.tag] = seg_results
            state.segment_results[segment.tag] = seg_results

        # 2. Run holistic analyses — Phase 20 real classes use evaluate(arch_tag: str).
        #    Stubs (Phase 18/19b backward compat) accept this signature too.
        arch_tag = mission.architecture
        results.regulatory = self.analyses.regulatory.evaluate(arch_tag)
        results.insurance = self.analyses.insurance.evaluate(arch_tag)
        results.operations = self.analyses.operations.evaluate(arch_tag)
        results.launch_integration = self.analyses.launch_integration.evaluate(arch_tag)

        # Phase 19b / TRADES-01 — attach per-architecture evidence (if loaded by run.py)
        if arch_tag in self.analyses.arch_evidence:
            results.arch_evidence = self.analyses.arch_evidence[arch_tag]
        # else: no evidence for this architecture; arch_evidence stays None.

        return results
