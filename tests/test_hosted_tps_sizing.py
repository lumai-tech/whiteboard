"""Guards for the hosted HARLEM TPS sizing and the chain order that enables it.

TD-054 recorded ANALYSIS-SPEC §3.3-3.6 as *inert*: hosted sweep rows carried
`tps_mass_kg` / `tps_thickness_m` / bondline ratio of exactly 0, and the cause was
ordering rather than arithmetic. The sweep (Step 5) needed entry-corridor heat
loads that the corridor step (Step 7) had not produced yet, so it read either a
previous run's file or nothing at all — measured as `tps_mass_kg` 0.0120-0.0153
warm against 0.0 cold.

Two properties keep that fixed, and both are asserted here:

1. **The sizing has one implementation.** A second post-corridor implementation
   could let `tps_mass_kg` disagree with the `feasible` flag derived from it.
2. **The chain order holds.** The trade engine must run *after* the corridor and
   the enrichment, which is only possible because the deorbit step no longer
   writes `trade_study.json`. Restoring that write would silently restore the
   ordering knot, so the order is asserted against the source.

The third property — that unsized is represented as *absent* rather than as zero —
is asserted directly, because freezing known-absent evidence as a numerical zero
would certify the defect rather than record it.
"""

from __future__ import annotations

import ast
import pathlib
from types import SimpleNamespace

import pandas as pd
import pytest

from process.solution_space import _clear_unsized_hosted_tps_fields
from process.steps.entry_corridor import EntryCorridorArtefact
from process.steps.hosted_enrichment import (
    HostedTpsEnrichmentError,
    _hosted_heat_loads,
    run_hosted_tps_enrichment_step,
)
from process.steps.hosted_tps import (
    CorridorHeatLoad,
    HostedScenarioInputs,
    hosted_row_fields,
    is_hosted_cubelab_iod,
    non_hosted_row_fields,
)

_RUN_MODULE = pathlib.Path("process/run.py")

# The measured Hosted Demonstrator corridor record, from outputs/entry_corridor.json.
_CORRIDOR = CorridorHeatLoad(
    Q_total_J_m2=258107918.32314593,
    q_peak_W_m2=2847495.572513409,
    t_eip_to_80km_s=159.23302492637123,
    nominal_alt_km=550.0,
)

# The hosted concept's declared inputs, as MISSION.yaml resolves them.
_SCENARIO = HostedScenarioInputs(
    survival_unit_mass_kg=0.08,
    cd=1.05,
    diameter_m=0.20,
    entry_mass_kg=6.0,
    mission_duration_days=90.0,
    payload_mass_kg=1.0,
    avionics_mass_kg=1.5,
    biology_minimum_days=28.0,
    programme_max_duration_days=180.0,
    bondline_feasibility_gate=False,
)

_ROW = {
    "orbit_alt_km": 550.0,
    "host_duration_days": 90.0,
    "row_subsystem_mass_kg": 2.915,
    "row_entry_mass_kg": 6.0,
    "row_tps_mass_kg": 0.0,
}


def _fields(corridor: CorridorHeatLoad | None, **overrides: float) -> dict:
    row = {**_ROW, **overrides}
    return hosted_row_fields(scenario=_SCENARIO, corridor=corridor, **row)


# ---------------------------------------------------------------------------
# The sizing produces real numbers when the corridor is available
# ---------------------------------------------------------------------------


def test_corridor_sizes_tps_to_non_zero_mass_and_thickness() -> None:
    """The defect TD-054 recorded: these were 0 for every hosted row."""
    fields = _fields(_CORRIDOR)
    assert fields["tps_mass_kg"] > 0.0, (
        "hosted TPS mass is still zero with a real corridor heat load — the sizing "
        "is inert again (TD-054)"
    )
    assert fields["tps_thickness_m"] > 0.0
    assert fields["bondline_penetration_ratio"] > 0.0


def test_unsized_rows_report_absent_not_zero() -> None:
    """Without a corridor the TPS fields are *missing*, never zero.

    A zero would assert a sized mass of zero — absent evidence presented as a
    number. Downstream, an absent key means the sweep's value stands until
    enrichment supplies one.
    """
    fields = _fields(None)
    assert "tps_mass_kg" not in fields
    assert "tps_thickness_m" not in fields
    assert fields["bondline_penetration_ratio"] == 0.0


def test_hosted_sweep_rows_remove_legacy_tps_zero_sentinels() -> None:
    """The base row must not retain adapter zeroes while waiting for Step 7.05."""
    base = {"tps_mass_kg": 0.0, "tps_thickness_m": 0.0, "other": 1.0}
    _clear_unsized_hosted_tps_fields(base)
    assert base == {"other": 1.0}


def test_zero_heat_load_corridor_is_treated_as_unusable() -> None:
    """A corridor record present but carrying no heat load sizes nothing."""
    empty = CorridorHeatLoad(
        Q_total_J_m2=0.0, q_peak_W_m2=0.0, t_eip_to_80km_s=0.0, nominal_alt_km=550.0
    )
    assert "tps_mass_kg" not in _fields(empty)


def _hosted_enrichment_inputs() -> tuple[SimpleNamespace, SimpleNamespace]:
    concept = SimpleNamespace(
        name="Hosted_IOD",
        architecture="hosted_cubelab_iod",
        physics_check={},
    )
    scenario = SimpleNamespace(
        name="Hosted Demonstrator",
        architecture="hosted_cubelab_iod",
    )
    return concept, scenario


@pytest.mark.parametrize(
    ("records", "message"),
    [
        ({}, "no entry-corridor record"),
        (
            {"Hosted Demonstrator": {"Q_total_J_m2": 0.0, "q_peak_W_m2": 0.0}},
            "unusable entry-corridor heat load",
        ),
    ],
)
def test_enrichment_fails_closed_without_usable_hosted_corridor_evidence(
    records: dict[str, dict[str, float]], message: str
) -> None:
    """The trade engine must never receive an unsized hosted sweep frame.

    Since Arc C5 (TD-055) this step writes nothing at all — the parquet is
    published once, later — so raising is the whole of its fail-closed behaviour:
    the exception stops the chain before publication can run.
    """
    from process.steps.state import StepStatus

    concept, scenario = _hosted_enrichment_inputs()
    frame = pd.DataFrame([{"scenario": concept.name, "feasible": True}])
    status = StepStatus(values={})

    with pytest.raises(HostedTpsEnrichmentError, match=message):
        run_hosted_tps_enrichment_step(
            frame,
            SimpleNamespace(missions=[concept], shared=None),
            [scenario],
            EntryCorridorArtefact.from_records(records),
            status,
        )

    assert status.values["hosted_tps_enrichment"] == "error"


def test_enrichment_rejects_duplicate_hosted_architecture_keys() -> None:
    """The architecture join must not silently choose one duplicate concept."""
    concept, scenario = _hosted_enrichment_inputs()
    duplicate = SimpleNamespace(
        name="Other_Hosted",
        architecture="hosted_cubelab_iod",
    )
    artefact = EntryCorridorArtefact.from_records(
        {scenario.name: {"Q_total_J_m2": 1.0, "q_peak_W_m2": 1.0}}
    )

    with pytest.raises(HostedTpsEnrichmentError, match="multiple mission concepts"):
        _hosted_heat_loads(
            SimpleNamespace(missions=[concept, duplicate], shared=None),
            [scenario],
            artefact,
        )


def test_altitude_scaling_is_monotonic() -> None:
    """Higher orbit → larger scaled heat load → more TPS mass (§3.3)."""
    low = _fields(_CORRIDOR, orbit_alt_km=400.0)["tps_mass_kg"]
    high = _fields(_CORRIDOR, orbit_alt_km=700.0)["tps_mass_kg"]
    assert high > low


# ---------------------------------------------------------------------------
# Total mass and feasibility are recomputed from the sized mass
# ---------------------------------------------------------------------------


def test_total_mass_includes_the_sized_tps_and_survival_unit() -> None:
    fields = _fields(_CORRIDOR)
    expected = (
        _SCENARIO.payload_mass_kg
        + _SCENARIO.avionics_mass_kg
        + _ROW["row_subsystem_mass_kg"]
        + fields["tps_mass_kg"]
        + _SCENARIO.survival_unit_mass_kg
    )
    assert fields["total_mass_kg"] == pytest.approx(expected)
    # Sizing the TPS must move the total, or the recomputation is not wired through.
    assert fields["total_mass_kg"] > _fields(None)["total_mass_kg"]


def test_mass_margin_is_one_number_derived_from_the_recomputed_total() -> None:
    """The gate and the published field must not disagree.

    The inline block had two margins: the gate read the *pre*-recompute total (0
    for a hosted row, so the gate was structurally dead) while the published
    `mass_margin_fraction` used the recomputed one.
    """
    fields = _fields(_CORRIDOR)
    expected = (
        _ROW["row_entry_mass_kg"] - fields["total_mass_kg"]
    ) / _ROW["row_entry_mass_kg"]
    assert fields["mass_margin_fraction"] == pytest.approx(expected)


def test_negative_mass_margin_now_closes_feasibility() -> None:
    """The gate is live, not dead: exceed the entry budget and the row fails."""
    fields = _fields(_CORRIDOR, row_subsystem_mass_kg=100.0)
    assert fields["mass_margin_fraction"] < 0
    assert fields["feasible"] is False
    assert "mass_margin" in fields["constraint_violated"]


def test_science_window_outside_bounds_closes_feasibility() -> None:
    fields = _fields(_CORRIDOR, host_duration_days=1.0)
    assert fields["feasible"] is False
    assert "science_window" in fields["constraint_violated"]
    assert fields["science_gate_closed"] is False


def test_feasible_is_absent_when_no_gate_fails() -> None:
    """Merging the result must never resurrect a row the MDA ruled out."""
    fields = _fields(_CORRIDOR)
    assert "feasible" not in fields
    assert "constraint_violated" not in fields


# ---------------------------------------------------------------------------
# Idempotence — what makes calling the same helper twice safe
# ---------------------------------------------------------------------------


def test_sizing_is_idempotent_across_reapplication() -> None:
    """Enrichment re-applies the helper to rows the sweep already touched.

    So the second application must read the first's output and reach the same
    answer. A margin computed from the pre-recompute total would not.
    """
    first = _fields(_CORRIDOR)
    second = hosted_row_fields(
        scenario=_SCENARIO,
        corridor=_CORRIDOR,
        orbit_alt_km=_ROW["orbit_alt_km"],
        host_duration_days=_ROW["host_duration_days"],
        row_subsystem_mass_kg=_ROW["row_subsystem_mass_kg"],
        row_entry_mass_kg=_ROW["row_entry_mass_kg"],
        row_tps_mass_kg=first["tps_mass_kg"],
    )
    assert first == second


def test_enrichment_over_an_unsized_row_matches_a_direct_sizing() -> None:
    """sweep(corridor=None) then enrich(corridor) == size once with the corridor."""
    unsized = _fields(None)
    enriched = hosted_row_fields(
        scenario=_SCENARIO,
        corridor=_CORRIDOR,
        orbit_alt_km=_ROW["orbit_alt_km"],
        host_duration_days=_ROW["host_duration_days"],
        row_subsystem_mass_kg=_ROW["row_subsystem_mass_kg"],
        row_entry_mass_kg=_ROW["row_entry_mass_kg"],
        row_tps_mass_kg=unsized.get("tps_mass_kg", 0.0),
    )
    assert enriched == _fields(_CORRIDOR)


def test_non_hosted_rows_are_not_applicable_rather_than_unsized() -> None:
    """HARLEM does not apply to a non-hosted row, so zero is the honest value."""
    fields = non_hosted_row_fields(row_entry_mass_kg=6.0, row_total_mass_kg=5.0)
    assert fields["bondline_penetration_ratio"] == 0.0
    assert fields["science_window_days"] == 0.0
    assert fields["bondline_feasible"] is True
    assert "tps_mass_kg" not in fields


def test_architecture_keyed_dispatch_ignores_the_display_name() -> None:
    """Dispatch is on `architecture`, not on a renameable name string."""

    class _Scenario:
        def __init__(self, name: str, architecture: str | None) -> None:
            self.name = name
            self.architecture = architecture

    assert is_hosted_cubelab_iod(_Scenario("anything", "hosted_cubelab_iod"))
    assert not is_hosted_cubelab_iod(_Scenario("Hosted_IOD", "stage_ride"))
    assert not is_hosted_cubelab_iod(_Scenario("Hosted_IOD", None))


# ---------------------------------------------------------------------------
# Structural guards: one implementation, and the order that makes it possible
# ---------------------------------------------------------------------------


def test_hosted_row_sizing_has_one_implementation_and_two_callers() -> None:
    """A second implementation is how mass and feasibility drift apart.

    Scoped to the *sweep-row* sizing. `process/run.py` also calls
    `compute_harlem_sizing`, for the entry-segment forebody/backshell mass split
    (D-20) — a different quantity for all architectures, unscaled by altitude, and
    not a duplicate of this. What must not exist is a second computation of a
    hosted row's `tps_mass_kg`/`feasible` pair.
    """
    definers = sorted(
        path
        for path in pathlib.Path("process").rglob("*.py")
        if "def hosted_row_fields(" in path.read_text()
    )
    assert definers == [pathlib.Path("process/steps/hosted_tps.py")], (
        f"hosted_row_fields is defined in {definers}; expected exactly one module."
    )

    callers = sorted(
        path
        for path in pathlib.Path("process").rglob("*.py")
        if "hosted_row_fields(" in path.read_text() and path not in definers
    )
    assert callers == [
        pathlib.Path("process/solution_space.py"),
        pathlib.Path("process/steps/hosted_enrichment.py"),
    ], (
        f"hosted_row_fields is called from {callers}. Expected exactly the sweep and "
        "the enrichment step: both must share one implementation so a row's TPS mass "
        "and its feasibility flag cannot come from different arithmetic."
    )


def test_deorbit_step_no_longer_writes_the_trade_study() -> None:
    """The detached side effect that used to force the ordering knot.

    `run_trade_engine` reads only the sweep parquet, so the deorbit step's append
    to `trade_study.json` was the sole reason the trade engine had to precede the
    corridor — and therefore the reason the sweep could not see corridor heat
    loads. Reintroducing the write here would restore that.
    """
    source = _RUN_MODULE.read_text()
    segment = source.split("# Step 6.5: De-orbit")[1].split("# Step 7:")[0]
    # Comments in this segment discuss the removed write by name, so compare code.
    deorbit_segment = "\n".join(
        line for line in segment.splitlines() if not line.lstrip().startswith("#")
    )
    assert "trade_study.json" not in deorbit_segment, (
        "the deorbit step writes trade_study.json again. That write forces the "
        "trade engine ahead of the entry corridor and re-breaks the hosted TPS "
        "sizing (TD-054). It belongs in the assembly step."
    )


def _call_line(tree: ast.Module, func_name: str) -> int:
    lines = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == func_name
    ]
    assert lines, f"expected a call to {func_name}() in {_RUN_MODULE}"
    return min(lines)


def test_pipeline_orders_sweep_corridor_enrichment_then_trade_engine() -> None:
    """The chain order is the fix; assert it rather than trusting a comment."""
    tree = ast.parse(_RUN_MODULE.read_text())
    order = [
        "run_sweep",
        "run_entry_corridor_step",
        "run_hosted_tps_enrichment_step",
        "run_trade_engine",
        "merge_deorbit_into_trade_study",
    ]
    lines = [_call_line(tree, name) for name in order]
    assert lines == sorted(lines), (
        "pipeline steps are out of order: "
        + ", ".join(f"{n}@{ln}" for n, ln in zip(order, lines, strict=True))
        + ". The corridor and the hosted enrichment must precede the trade engine, "
        "and the deorbit merge must follow it."
    )
