"""Tests for the extracted entry-corridor pipeline chain."""

from __future__ import annotations

import dataclasses
import json
import re
import types
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from analyses.astrodynamics import entry_corridor as entry_corridor_analysis
from analyses.astrodynamics import trajectory as trajectory_analysis
from analyses.types import CorridorResult, TrajectoryResult, TrajectoryTimeSeries
from process.steps import entry_corridor
from process.steps.state import RunConfiguration, RunInputs, StepStatus


def _corridor_result() -> CorridorResult:
    return CorridorResult(
        velocity_sweep_ms=(6000.0, 7500.0, 8500.0),
        fpa_decel_deg=(-2.0, float("nan"), -2.5),
        fpa_heat_flux_deg=(-1.5, -1.8, -2.0),
        fpa_heat_load_deg=(-1.2, -1.4, -1.6),
        fpa_skip_out_deg=(-0.5, -0.6, -0.7),
        corridor_width_deg=1.5,
        margin_decel_deg=0.5,
        margin_heat_flux_deg=0.4,
        margin_heat_load_deg=0.6,
        margin_skip_out_deg=0.3,
        nominal_fpa_deg=-1.4,
        nominal_velocity_ms=7800.0,
        tps_design_driver="hf_sizing",
    )


def _trajectory(fpa_deg: float) -> TrajectoryResult:
    return TrajectoryResult(
        peak_decel_g=1.0,
        peak_heating_alt_km=80.0,
        peak_heating_vel_ms=6000.0,
        rho_stag_peak_kg_m3=1e-4,
        heat_load_proxy_J=1.0,
        shear_proxy_Pa=1.0,
        feasible=True,
        constraint_violated=None,
        time_series=TrajectoryTimeSeries(
            time_s=(0.0, 100.0),
            alt_km=(120.0, 0.5),
            vel_ms=(7800.0, 100.0),
            fpa_deg=(fpa_deg, fpa_deg),
            heating_rate_W_m2=(0.0, 1.0),
        ),
    )


def _scenario(name: str = "Stage_Ride") -> types.SimpleNamespace:
    return types.SimpleNamespace(name=name, entry_mass_kg=50.0, diameter_m=0.6, cd=1.05)


def test_run_inputs_are_frozen_while_status_is_a_separate_sink() -> None:
    inputs = RunInputs(
        mission=object(),
        data={},
        methods={},
        registry=None,
        configuration=RunConfiguration(workers=1, scenario=None),
    )
    statuses: dict[str, str] = {}

    with pytest.raises(dataclasses.FrozenInstanceError):
        inputs.registry = object()  # type: ignore[misc]
    StepStatus(statuses).report("corridor", "pass")
    assert statuses == {"corridor": "pass"}


def test_entry_corridor_is_produced_in_memory_then_written_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    statuses: dict[str, str] = {}
    monkeypatch.setattr(entry_corridor_analysis, "compute_entry_corridor", lambda **_: _corridor_result())
    monkeypatch.setattr(
        trajectory_analysis,
        "integrate_3dof",
        lambda **values: _trajectory(values["fpa_deg"]),
    )

    artefact = entry_corridor.run_entry_corridor_step(
        [_scenario()], {}, {"Stage_Ride": {"eip_velocity_ms": 7800.0}}, -1.8, StepStatus(statuses)
    )

    assert statuses["corridor"] == "pass"
    record = artefact.record_for("Stage_Ride")
    assert record is not None
    assert isinstance(record, Mapping)
    assert not isinstance(record, dict)
    assert artefact.entry_downrange_km("Stage_Ride") > 0.0
    with pytest.raises(TypeError):
        artefact.scenarios["another"] = {}  # type: ignore[index]

    output = tmp_path / "entry_corridor.json"
    entry_corridor.write_entry_corridor(artefact, StepStatus(statuses), output)
    data = json.loads(output.read_text(), parse_constant=lambda _: float("nan"))
    record = data["Stage_Ride"]
    assert all(field.name in record for field in dataclasses.fields(CorridorResult))
    assert set(record["sizing_trajectories"]) == {"nominal", "hf_sizing", "hl_sizing"}
    assert record["t_eip_to_80km_s"] == 100.0


def test_entry_corridor_failure_returns_empty_artefact(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    statuses: dict[str, str] = {}

    def boom(**_: Any) -> CorridorResult:
        raise RuntimeError("boom")

    monkeypatch.setattr(entry_corridor_analysis, "compute_entry_corridor", boom)
    artefact = entry_corridor.run_entry_corridor_step([_scenario()], {}, {}, -1.8, StepStatus(statuses))

    assert artefact.scenarios == {}
    assert statuses["corridor"] == "error"
    assert "Entry corridor error: boom" in capsys.readouterr().out


def test_entry_corridor_preserves_completed_scenarios_after_a_later_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statuses: dict[str, str] = {}
    calls = 0

    def corridor_then_boom(**_: Any) -> CorridorResult:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("boom")
        return _corridor_result()

    monkeypatch.setattr(entry_corridor_analysis, "compute_entry_corridor", corridor_then_boom)
    monkeypatch.setattr(
        trajectory_analysis,
        "integrate_3dof",
        lambda **values: _trajectory(values["fpa_deg"]),
    )
    artefact = entry_corridor.run_entry_corridor_step(
        [_scenario("first"), _scenario("second")], {}, {}, -1.8, StepStatus(statuses)
    )

    assert artefact.record_for("first") is not None
    assert artefact.record_for("second") is None
    assert statuses["corridor"] == "error"


def test_entry_corridor_has_one_writer_and_no_same_run_disk_consumer() -> None:
    """One writer, and no pipeline module *loads* the artefact mid-run.

    The name used to overclaim: it inspected three hand-listed files, so the
    "no same-run disk consumer" half asserted far less than it said. The read it
    could not see was `requirements_gen` loading `entry_corridor.json` at Step 8,
    now closed by passing re-keyed records instead.

    Scope note, so this docstring does not overclaim in turn: `requirements_gen`
    still loads **three** other same-run artefacts — `trade_study.json`,
    `visibility.json` and `monte_carlo.parquet` (TD-059). They are the same rule-3
    class. This test covers the entry corridor only, which is what its name says.
    """
    run_source = Path("process/run.py").read_text()
    step_source = Path("process/steps/entry_corridor.py").read_text()
    inclination_source = Path("process/steps/inclination_visibility.py").read_text()

    assert 'Path("outputs/entry_corridor.json").write_text' not in run_source
    assert "write_entry_corridor(entry_corridor, status)" in run_source
    assert step_source.count("write_text(") == 1
    assert "entry_downrange_km_from_corridor" not in run_source
    assert "entry_downrange_km_from_corridor" not in inclination_source
    assert '"outputs/entry_corridor.json"' in run_source
    assert "if isinstance(cr_for_arch, Mapping):" in run_source

    # The clause the name promises, now actually enforced across `process/`
    # rather than three hand-listed files.
    #
    # Matches *load and path-construction* expressions, not every mention of the
    # filename: `requirements_gen` legitimately names it in provenance strings
    # ("basis": "entry_corridor.json [X].corridor_width_deg"), and `run.py` names
    # it as a bare list element to hash in the run manifest. Neither is a read,
    # and a text search cannot tell the difference.
    load_expression = re.compile(
        r"(?:_load_json|_load_parquet|read_text|read_parquet|json\.load|open\(|"
        r"Path\(|outputs_dir\s*/|_OUTPUTS\w*\s*/)[^\n]{0,60}entry_corridor\.json"
    )
    # Declared post-run consumers: the v2 API serves the *finished* artefact to
    # clients after the run, which is what a published output is for.
    allowed = {
        Path("process/steps/entry_corridor.py"),  # the owner
        Path("process/platform/api/_entry.py"),
        Path("process/platform/api/plots.py"),
    }
    loaders = sorted(
        path
        for path in Path("process").rglob("*.py")
        if path not in allowed
        and load_expression.search(
            "\n".join(
                line
                for line in path.read_text().splitlines()
                if not line.lstrip().startswith("#")
            )
        )
    )
    assert loaders == [], (
        f"pipeline modules load entry_corridor.json mid-run: {loaders}. "
        "A same-run re-read of a produced artefact is ADR-0006 rule 3; pass the "
        "EntryCorridorArtefact, or its concept-keyed records from "
        "process.steps.concept_naming, as a value instead."
    )

    # `corridor_by_concept` defaults to "no corridor produced" so unit tests can
    # exercise that state. The default must never be what the pipeline gets:
    # omitting the argument here would silently restore TD-058's `not_computed`
    # stubs with no read to notice and no error to raise.
    assert "corridor_records_by_concept(entry_corridor, mission, scenarios_to_run)" in run_source, (
        "run.py does not pass concept-keyed corridor records to requirements "
        "generation. The parameter's default means 'no corridor was produced', so "
        "dropping the argument degrades every corridor-derived requirement stub to "
        "not_computed silently (TD-058)."
    )


def test_entry_corridor_remains_in_manifest() -> None:
    source = Path("process/run.py").read_text()
    start = source.index("for output_file in [")
    end = source.index("]:", start)
    assert '"outputs/entry_corridor.json"' in source[start:end]


def test_corridor_analysis_stays_out_of_sweep_workers() -> None:
    for forbidden_path in ("process/solution_space.py", "process/mda_kernel.py"):
        source = Path(forbidden_path).read_text()
        body = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
        assert "compute_entry_corridor" not in body
