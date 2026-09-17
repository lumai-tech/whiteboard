from __future__ import annotations

from collections.abc import Callable

from analyses.types import (
    ParametricCostResult,
    ReconciliationResult,
    WBSCostResult,
    WBSItem,
)

# PRD constant: 20% programme margin applied to subtotal (PHYS-18)
_PROGRAMME_MARGIN_FRACTION = 0.20
# Default test burden fraction: 15% of team burn (PHYS-18)
_TEST_BURDEN_FRACTION = 0.15
# Hours per person per calendar month
_HOURS_PER_MONTH = 160.0


def parametric_cost(
    team_size: float,
    schedule_months: float,
    blended_rate_GBP: float,  # noqa: N803  # GBP = British Pounds currency unit
    launch_cost_GBP: float,  # noqa: N803  # GBP = British Pounds currency unit
    test_burden_fraction: float = _TEST_BURDEN_FRACTION,
) -> ParametricCostResult:
    """Top-down parametric cost estimate.

    team_size in FTEs, schedule_months in calendar months,
    blended_rate_GBP in £/person/month.

    Formula (PHYS-18):
        team_burn  = team_size × schedule_months × blended_rate_GBP × 160 hrs/month
        test_cost  = team_burn × test_burden_fraction
        subtotal   = team_burn + launch_cost + test_cost
        margin     = subtotal × 0.20  [programme margin, PRD constant]
        total      = subtotal + margin
    """
    team_burn_GBP = team_size * schedule_months * blended_rate_GBP * _HOURS_PER_MONTH  # noqa: N806  # GBP = British Pounds
    test_cost_GBP = team_burn_GBP * test_burden_fraction  # noqa: N806  # GBP = British Pounds
    subtotal = team_burn_GBP + launch_cost_GBP + test_cost_GBP
    programme_margin_GBP = subtotal * _PROGRAMME_MARGIN_FRACTION  # noqa: N806  # GBP = British Pounds
    total_GBP = subtotal + programme_margin_GBP  # noqa: N806  # GBP = British Pounds
    return ParametricCostResult(
        team_burn_GBP=team_burn_GBP,
        launch_cost_GBP=launch_cost_GBP,
        test_cost_GBP=test_cost_GBP,
        programme_margin_GBP=programme_margin_GBP,
        total_GBP=total_GBP,
    )


def wbs_cost(wbs_items: list[WBSItem]) -> WBSCostResult:
    """Bottom-up WBS rollup.

    Scenario B callers include propulsion WBSItem; Scenario A callers do not.
    This function does not branch on scenario name. Scenario-specific line items
    are the caller's responsibility (PHYS-21).

    Parameters
    ----------
    wbs_items:
        List of WBSItem entries. Each item contributes labour_hours ×
        rate_GBP_per_hour + hardware_cost_GBP to the total.

    Returns
    -------
    WBSCostResult with items frozen as a tuple and total_GBP summed.
    """
    total = sum(item.total_GBP for item in wbs_items)
    return WBSCostResult(items=tuple(wbs_items), total_GBP=total)


def cost_reconciliation(
    parametric: ParametricCostResult,
    wbs: WBSCostResult,
) -> ReconciliationResult:
    """Reconcile parametric vs WBS cost estimates (PHYS-20).

    delta_fraction = (parametric.total_GBP - wbs.total_GBP) / max(wbs.total_GBP, 1.0)
    high_uncertainty = True if abs(delta_fraction) > 0.30

    A high_uncertainty flag signals the trade engine and the Cost Model view that
    the two cost methods disagree by more than 30%, reducing confidence in the
    cost_efficiency MOE score.
    """
    delta_fraction = (parametric.total_GBP - wbs.total_GBP) / max(wbs.total_GBP, 1.0)
    high_uncertainty = abs(delta_fraction) > 0.30
    return ReconciliationResult(
        parametric_GBP=parametric.total_GBP,
        wbs_GBP=wbs.total_GBP,
        delta_fraction=delta_fraction,
        high_uncertainty=high_uncertainty,
    )


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "parametric_cost": parametric_cost,
    "wbs_cost": wbs_cost,
    "cost_reconciliation": cost_reconciliation,
}
