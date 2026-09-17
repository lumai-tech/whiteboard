"""P5/P6 derived-caveat rules: every rule must fire *and* be able to fall silent.

A caveat that cannot turn itself off is decoration, not evidence, so each rule
below is paired: one case that triggers it and one where the triggering condition
has cleared. Percentages inside statements are asserted against values computed
from the record, never against literals authored in the projection.
"""

from __future__ import annotations

import pytest

from analyses.astrodynamics.oed_descent import propagate_geographic_descent
from process.platform.api._mission import (
    _circular_median_deg,
    _coupled_dispersion_caveats,
    _deployment_gate_reach,
    _descent_track_characterisation,
    _geographic_descent_caveats,
    _initial_bearing_deg,
)
from schema.oed import (
    CorrelatedSamplingPlan,
    CoupledDispersionPopulation,
    CoupledDispersionSample,
    DescentDeploymentEnvelope,
    ErrorBudgetContribution,
    EvidenceCaveat,
    GeographicDescentPopulation,
    ProportionInterval,
    WindLayer,
)
from tests.test_oed_descent import _request, _synthetic_area

# --------------------------------------------------------------------------- P5


def _descent_population(
    *,
    maximum_mach: float = 2.0,
    maximum_dynamic_pressure_pa: float = 8_000.0,
    wind_layers: tuple[WindLayer, ...] = (),
    recovery_area: object | None = None,
) -> GeographicDescentPopulation:
    """Propagate a real P5 population through the kernel with a widened envelope.

    The shared `_request` builder pins every deployment window to a single value,
    which leaves no window to measure reach against. Widening it is the only
    change; the descent itself is the kernel's.
    """
    request = _request(
        wind_layers=wind_layers,
        recovery_area=recovery_area,  # type: ignore[arg-type]
    )
    envelope = DescentDeploymentEnvelope(
        minimum_altitude_m=0.0,
        maximum_altitude_m=1_000.0,
        minimum_mach=0.0,
        maximum_mach=maximum_mach,
        minimum_dynamic_pressure_pa=0.0,
        maximum_dynamic_pressure_pa=maximum_dynamic_pressure_pa,
    )
    return propagate_geographic_descent(
        request.model_copy(
            update={"descent_system": request.descent_system.model_copy(update={"deployment_envelope": envelope})}
        )
    )


def _statements(caveats: list) -> str:
    return " ".join(caveat.statement for caveat in caveats)


def test_p5_containment_blocked_caveat_fires_on_open_geometry_and_clears_on_supplied_geometry() -> None:
    blocked = _geographic_descent_caveats(_descent_population())
    supplied = _geographic_descent_caveats(_descent_population(recovery_area=_synthetic_area()))

    containment = [caveat for caveat in blocked if "Containment is blocked" in caveat.statement]
    assert len(containment) == 1
    assert containment[0].severity == "caution"
    assert "open-area" in containment[0].statement
    assert "OPEN" in containment[0].statement
    assert containment[0].basis_fields == [
        "recovery_area.area_id",
        "recovery_area.status",
        "recovery_linked_eip_envelope.status",
    ]

    assert not [caveat for caveat in supplied if "Containment is blocked" in caveat.statement]


def test_p5_deployment_window_caveat_reports_reach_without_claiming_a_binding_gate() -> None:
    # Observed deployment sits at altitude 1,000 m, Mach 0.5, q 1,000 Pa. Against
    # windows of 0-1,000 m, 0-2.0 and 0-8,000 Pa that is 100% / 25% / 12.5%.
    population = _descent_population(maximum_mach=2.0, maximum_dynamic_pressure_pa=8_000.0)

    reach = dict(_deployment_gate_reach(population))
    assert reach["altitude"] == pytest.approx(1.0)
    assert reach["Mach"] == pytest.approx(0.25)
    assert reach["dynamic pressure"] == pytest.approx(0.125)

    slack = [
        caveat
        for caveat in _geographic_descent_caveats(population)
        if "unevenly exercised" in caveat.statement
    ]
    assert len(slack) == 1
    assert slack[0].severity == "info"
    assert "altitude gate sits at 100%" in slack[0].statement
    assert "Mach reaches 25%" in slack[0].statement
    assert "dynamic pressure reaches 12.5%" in slack[0].statement
    # Reach measures the accepted deployment points only. It cannot establish
    # which gate bound deployment, and the statement must not claim that it can.
    assert "does not establish which gate bound deployment" in slack[0].statement
    assert "bounded by the" not in slack[0].statement
    assert "alone" not in slack[0].statement


def test_p5_deployment_slack_caveat_stays_silent_when_the_other_gates_are_exercised() -> None:
    # Narrowing the Mach and dynamic-pressure windows onto the observed values
    # takes both to 50% reach, leaving fewer than two gates with slack.
    population = _descent_population(maximum_mach=1.0, maximum_dynamic_pressure_pa=2_000.0)

    reach = dict(_deployment_gate_reach(population))
    assert reach["Mach"] == pytest.approx(0.5)
    assert reach["dynamic pressure"] == pytest.approx(0.5)

    assert "unevenly exercised" not in _statements(_geographic_descent_caveats(population))


def test_p5_calm_wind_caveat_fires_on_zero_drift_and_clears_under_layered_wind() -> None:
    calm = _geographic_descent_caveats(_descent_population())
    layered = _geographic_descent_caveats(
        _descent_population(
            wind_layers=(WindLayer(minimum_altitude_m=0.0, maximum_altitude_m=2_000.0, north_m_s=3.0, east_m_s=-4.0),)
        )
    )

    wind = [caveat for caveat in calm if "Wind is calm" in caveat.statement]
    assert len(wind) == 1
    assert wind[0].severity == "info"
    assert "all 1 lineages" in wind[0].statement
    assert set(wind[0].basis_fields) == {"samples[].wind_drift_north_m", "samples[].wind_drift_east_m"}

    assert "Wind is calm" not in _statements(layered)


def test_p5_recovery_readiness_caveats_fire_and_clear_with_their_record_conditions() -> None:
    supplied = _descent_population(recovery_area=_synthetic_area())
    open_geometry = _descent_population()
    no_lineage_contained = supplied.model_copy(
        update={
            "touchdown_inside_permitted_area_count": 0,
            "touchdown_outside_permitted_area_count": supplied.attempted_sample_count,
        }
    )

    synthetic_caveats = _geographic_descent_caveats(supplied, corridor_overlaps_declared=True)
    synthetic = _statements(synthetic_caveats)
    assert "synthetic test data" in synthetic
    synthetic_caveat = next(caveat for caveat in synthetic_caveats if "synthetic test data" in caveat.statement)
    assert synthetic_caveat.basis_fields == [
        "recovery_area.area_id",
        "recovery_area.status",
        "recovery_area.source",
    ]
    assert "synthetic test data" not in _statements(
        _geographic_descent_caveats(open_geometry, corridor_overlaps_declared=True)
    )

    conflict_caveats = _geographic_descent_caveats(supplied, corridor_overlaps_declared=False)
    conflict = _statements(conflict_caveats)
    assert "does not overlap the declared P3 entry corridor" in conflict
    assert "does not overlap the declared P3 entry corridor" not in synthetic
    conflict_caveat = next(
        caveat for caveat in conflict_caveats if "does not overlap the declared P3 entry corridor" in caveat.statement
    )
    assert conflict_caveat.basis_fields == [
        "recovery_linked_eip_envelope.vertices",
        "eip_corridor_intercept_comparison.eip_corridor",
    ]

    uncontained_caveats = _geographic_descent_caveats(no_lineage_contained, corridor_overlaps_declared=True)
    uncontained = _statements(uncontained_caveats)
    assert "No propagated P5 lineage landed" in uncontained
    assert "No propagated P5 lineage landed" not in synthetic
    uncontained_caveat = next(
        caveat for caveat in uncontained_caveats if "No propagated P5 lineage landed" in caveat.statement
    )
    assert uncontained_caveat.basis_fields == [
        "recovery_area.permitted_polygon",
        "touchdown_inside_permitted_area_count",
    ]


# --------------------------------------------------------------------------- P6


def _coupled_population(
    *,
    opportunity_count: int = 32,
    declared_variance_fraction: float = 0.05,
    convergence_met: bool = True,
    convergence_batches: tuple[float, ...] = (1.0, 1.0, 1.0, 1.0),
    containment_status: str = "blocked_recovery_geometry_open",
) -> CoupledDispersionPopulation:
    """Build a minimal valid P6 population with each rule input independently set."""
    sample_count = 32
    plan = CorrelatedSamplingPlan(
        seed=8,
        sample_count=sample_count,
        standard_deviations=(0.01, 0.01, 0.03, 0.02, 1.0, 1.0),
        correlation_matrix=tuple(
            tuple(1.0 if row == column else 0.0 for column in range(6)) for row in range(6)
        ),  # type: ignore[arg-type]
        convergence_batch_size=8,
        source="test correlated sampler",
    )
    samples = tuple(
        CoupledDispersionSample(
            sample_id=f"draw-{index:03d}",
            parent_lineage_id="case-001",
            terminal_outcome="recovery_geometry_open",
            standard_normal_draws=(0.0,) * 6,
            correlated_perturbations=(0.0,) * 6,
        )
        for index in range(sample_count)
    )
    # Six declared-input rows share the declared fraction; the two aggregate rows
    # carry no standard deviation and absorb the remainder, as the kernel does.
    declared_each = declared_variance_fraction / 6.0
    error_budget = tuple(
        ErrorBudgetContribution(
            group=name,
            standard_deviation=deviation,
            correlation_basis="test declared input",
            variance_fraction=declared_each,
        )
        for name, deviation in zip(plan.variable_order, plan.standard_deviations, strict=True)
    ) + (
        ErrorBudgetContribution(
            group="Parent/opportunity selection",
            correlation_basis="test between-parent variance",
            variance_fraction=(1.0 - declared_variance_fraction) * 0.4,
        ),
        ErrorBudgetContribution(
            group="Residual and interactions",
            correlation_basis="test residual",
            variance_fraction=(1.0 - declared_variance_fraction) * 0.6,
        ),
    )
    return CoupledDispersionPopulation(
        body_id="test_body",
        model_version="test-p6",
        sampling_plan=plan,
        samples=samples,
        attempted_sample_count=sample_count,
        parent_population_count=55,
        opportunity_count=opportunity_count,
        terminal_outcome_counts={"recovery_geometry_open": sample_count},
        opportunity_estimator_basis="conditional_on_reachable_parent",
        opportunity_interval=ProportionInterval(
            successes=opportunity_count,
            denominator=sample_count,
            confidence_level=0.95,
            lower=0.9,
            upper=1.0,
        ),
        containment_status=containment_status,  # type: ignore[arg-type]
        convergence_met=convergence_met,
        convergence_batches=convergence_batches,
        error_budget=error_budget,
        detailed_sample_sha256="a" * 64,
    )


def test_p6_conditional_denominator_caveat_fires_at_any_rate_not_only_the_ceiling() -> None:
    """The conditioning is material below the ceiling too.

    P6 re-propagates every draw, so a rate short of its denominator is a real
    completion rate that is *still* conditional on a reachable parent. An earlier
    version gated this on the ceiling to manufacture a silence condition, which
    suppressed the warning exactly where a reader is least likely to infer it.
    """
    pinned = _coupled_dispersion_caveats(_coupled_population(opportunity_count=32))
    short = _coupled_dispersion_caveats(_coupled_population(opportunity_count=30))

    for caveats, expected in ((pinned, "32/32"), (short, "30/32")):
        conditional = [item for item in caveats if "is conditional" in item.statement]
        assert len(conditional) == 1
        assert conditional[0].severity == "caution"
        assert expected in conditional[0].statement
        assert "cannot measure reachability" in conditional[0].statement

    # It silences only when the basis itself is no longer conditional. The field is
    # a single-valued Literal today, so this constructs the state directly to prove
    # the rule is keyed on the basis rather than firing unconditionally.
    unconditional = _coupled_population().model_copy(
        update={"opportunity_estimator_basis": "unconditional_population"}
    )
    assert "is conditional" not in _statements(_coupled_dispersion_caveats(unconditional))


def test_p6_ceiling_caveat_is_separate_and_clears_below_the_denominator() -> None:
    pinned = _coupled_dispersion_caveats(_coupled_population(opportunity_count=32))
    short = _coupled_dispersion_caveats(_coupled_population(opportunity_count=30))

    ceiling = [item for item in pinned if "sits at its ceiling" in item.statement]
    assert len(ceiling) == 1
    assert "All 32 draws" in ceiling[0].statement
    # No claim that saturation is automatic: every draw is re-propagated.
    assert "by construction" not in ceiling[0].statement

    assert "sits at its ceiling" not in _statements(short)


def test_p6_error_budget_caveat_computes_the_declared_share_and_clears_when_it_closes() -> None:
    open_budget = _coupled_dispersion_caveats(_coupled_population(declared_variance_fraction=0.077))
    closed_budget = _coupled_dispersion_caveats(_coupled_population(declared_variance_fraction=0.62))

    budget = [caveat for caveat in open_budget if "declared physical inputs explain" in caveat.statement]
    assert len(budget) == 1
    assert budget[0].severity == "caution"
    # 7.7% declared, so 92.3% unattributed - both computed from variance_fraction.
    assert "7.7%" in budget[0].statement
    assert "92.3%" in budget[0].statement

    assert "declared physical inputs explain" not in _statements(closed_budget)


def test_p6_convergence_caveat_fires_on_flat_batches_and_clears_when_they_move() -> None:
    flat = _coupled_dispersion_caveats(_coupled_population(convergence_batches=(1.0, 1.0, 1.0, 1.0)))
    moving = _coupled_dispersion_caveats(_coupled_population(convergence_batches=(0.94, 0.97, 1.0, 0.98)))
    unmet = _coupled_dispersion_caveats(
        _coupled_population(convergence_met=False, convergence_batches=(1.0, 1.0, 1.0, 1.0))
    )

    convergence = [caveat for caveat in flat if "all 4 batch estimates are identical" in caveat.statement]
    assert len(convergence) == 1
    assert convergence[0].severity == "caution"
    assert "100%" in convergence[0].statement

    assert "batch estimates are identical" not in _statements(moving)
    assert "batch estimates are identical" not in _statements(unmet)


def test_p6_containment_caveat_fires_while_blocked_and_clears_when_available() -> None:
    blocked = _coupled_dispersion_caveats(_coupled_population())
    available = _coupled_dispersion_caveats(_coupled_population(containment_status="available"))

    containment = [caveat for caveat in blocked if "Containment is blocked" in caveat.statement]
    assert len(containment) == 1
    assert containment[0].severity == "caution"
    assert "blocked_recovery_geometry_open" in containment[0].statement
    assert "All 32 draws" in containment[0].statement

    assert "Containment is blocked" not in _statements(available)


# ------------------------------------------------------------------- contract


def test_circular_median_survives_a_track_straddling_north() -> None:
    # A plain median over degrees returns 180 here -- the reciprocal of the
    # truth -- which would point an EIP corridor the wrong way entirely.
    assert _circular_median_deg([359.0, 1.0]) == pytest.approx(0.0, abs=1e-9)
    assert _circular_median_deg([350.0, 355.0, 5.0, 10.0]) == pytest.approx(0.0, abs=1e-9)
    # Away from the wrap it agrees with the ordinary median.
    assert _circular_median_deg([340.0, 347.0, 355.0]) == pytest.approx(347.0, abs=1e-9)


def test_initial_bearing_is_angular_and_needs_no_earth_model() -> None:
    due_north = _initial_bearing_deg(
        from_latitude_deg=0.0, from_longitude_deg=0.0, to_latitude_deg=10.0, to_longitude_deg=0.0
    )
    due_east = _initial_bearing_deg(
        from_latitude_deg=0.0, from_longitude_deg=0.0, to_latitude_deg=0.0, to_longitude_deg=10.0
    )

    assert due_north == pytest.approx(0.0, abs=1e-9)
    assert due_east == pytest.approx(90.0, abs=1e-9)


def test_track_characterisation_is_absent_without_upstream_geometry() -> None:
    # The block must be absent, never zero or a surrogate, when the upstream
    # entry record carries no trace and no kernel downrange.
    population = _descent_population()
    entry_population = population_entry_stub = _request().entry_population
    stripped = population_entry_stub.model_copy(
        update={
            "samples": tuple(
                sample.model_copy(update={"trace": (), "downrange_m": None})
                for sample in entry_population.samples
            )
        }
    )

    bearing, minimum, maximum = _descent_track_characterisation(population, stripped)

    assert bearing is None
    assert minimum is None
    assert maximum is None


def test_caveat_contract_requires_a_named_basis() -> None:
    with pytest.raises(ValueError, match="basis_fields"):
        EvidenceCaveat(severity="info", statement="derived", basis_fields=())
    with pytest.raises(ValueError, match="must each name a record field"):
        EvidenceCaveat(severity="info", statement="derived", basis_fields=("  ",))
