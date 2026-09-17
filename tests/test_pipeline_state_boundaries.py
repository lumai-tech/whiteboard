"""Structural guards for ADR-0006's pipeline state model (Arc C3).

ADR-0006 splits pipeline state into three categories: frozen `RunInputs`,
per-chain artefacts, and one mutable status sink. The immutability half of that
rests on `Mapping` annotations — and `Mapping` is a **static** boundary only.
Verified: `frozen=True` blocks rebinding a field, but mutating *through* a
`Mapping`-annotated field succeeds at runtime.

So enforcement was mypy's alone, and mypy could not carry it. The gated count was
251 against a `MYPY_CEILING` of 285, and `scripts/lint_ceilings.py` reports a
below-ceiling mypy result as informational by design (the count is
toolchain-sensitive). A `RunInputs` mutation therefore produced a mypy error that
failed no gate and appeared in no output anyone reads.

These tests close that gap without depending on the global count. They assert the
*shape* of the state model, which is what ADR-0006 actually decided.
"""

from __future__ import annotations

import ast
import dataclasses
import pathlib

import pytest

from process.steps.state import RunConfiguration, RunInputs, StepStatus

_STATE_MODULE = pathlib.Path("process/steps/state.py")

# Annotations that permit in-place mutation of a shared value. A `RunInputs` field
# with one of these is a mutable field on a frozen input, which ADR-0006 forbids:
# "A field that steps mutate is an artefact or a sink by definition."
_MUTABLE_ANNOTATIONS = (
    "dict[",
    "list[",
    "set[",
    "MutableMapping",
    "MutableSequence",
)
_PIPELINE_VISIBILITY_CONSUMERS = (
    pathlib.Path("process/run.py"),
    pathlib.Path("process/steps/inclination_visibility.py"),
)


def _class_fields(class_name: str) -> dict[str, str]:
    tree = ast.parse(_STATE_MODULE.read_text())
    node = next(
        item
        for item in tree.body
        if isinstance(item, ast.ClassDef) and item.name == class_name
    )
    return {
        stmt.target.id: ast.unparse(stmt.annotation)
        for stmt in node.body
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
    }


@pytest.mark.parametrize("frozen_type", [RunInputs, RunConfiguration])
def test_shared_inputs_are_frozen(frozen_type: type) -> None:
    """Rebinding a field must fail at runtime, not only under a type checker."""
    params = dataclasses.fields(frozen_type)
    assert params, f"{frozen_type.__name__} declares no fields"
    assert frozen_type.__dataclass_params__.frozen, (  # type: ignore[attr-defined]
        f"{frozen_type.__name__} must be frozen: it carries values steps read but "
        "never own. ADR-0006 category 1."
    )


def test_run_inputs_declares_no_mutable_field() -> None:
    """A frozen dataclass does not stop mutation *through* a field.

    `frozen=True` blocks `inputs.data = {}` but not `inputs.data["k"] = 1`. So the
    annotation is the only thing standing between a shared input and a hidden
    write, and it has to be a read-only type.
    """
    offenders = {
        name: annotation
        for name, annotation in _class_fields("RunInputs").items()
        if annotation == "Any" or any(marker in annotation for marker in _MUTABLE_ANNOTATIONS)
    }
    assert not offenders, (
        f"RunInputs fields annotated with a mutable type: {offenders}. Use Mapping / "
        "Sequence so a write is a type error, or move the value to an artefact "
        "(produced by one step) or to StepStatus (the one sink). ADR-0006 rule 4."
    )


@pytest.mark.parametrize("path", _PIPELINE_VISIBILITY_CONSUMERS)
def test_pipeline_visibility_calls_receive_entry_corridor_blackout(path: pathlib.Path) -> None:
    """Pipeline consumers receive blackout data from the in-memory artefact."""
    tree = ast.parse(path.read_text())
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "compute_contact_windows"
    ]
    assert calls, f"expected a compute_contact_windows call in {path}"
    for call in calls:
        blackout = next((item.value for item in call.keywords if item.arg == "blackout_intervals"), None)
        assert blackout is not None, f"{path} reparses entry_corridor.json via the path fallback"
        assert ast.unparse(blackout) == "entry_corridor.blackout_intervals()" or ast.unparse(
            blackout
        ) == "blackout_intervals"


def test_status_sink_is_the_only_mutable_state_class() -> None:
    """Exactly one mutable carrier, so a reader can tell what a step may write.

    ADR-0006 rejected a catch-all mutable context. The check is that the mutable
    surface stays a single, named, single-purpose class rather than growing a
    second one that quietly becomes the God object.
    """
    tree = ast.parse(_STATE_MODULE.read_text())
    mutable: list[str] = []
    for item in tree.body:
        if not isinstance(item, ast.ClassDef):
            continue
        frozen = any(
            isinstance(dec, ast.Call)
            and any(
                kw.arg == "frozen" and getattr(kw.value, "value", False) is True
                for kw in dec.keywords
            )
            for dec in item.decorator_list
        )
        is_dataclass = any("dataclass" in ast.unparse(dec) for dec in item.decorator_list)
        if is_dataclass and not frozen:
            mutable.append(item.name)
    assert mutable == ["StepStatus"], (
        f"expected StepStatus to be the only mutable state class; found {mutable}. "
        "A second mutable carrier is how a catch-all context returns."
    )


def test_status_sink_accumulates_and_does_not_carry_inputs() -> None:
    """The sink reports; it does not become a place to stash shared values."""
    status = StepStatus(values={})
    status.report("entry_corridor", "pass")
    status.report("visibility", "error")
    assert status.values == {"entry_corridor": "pass", "visibility": "error"}

    fields = _class_fields("StepStatus")
    assert set(fields) == {"values"}, (
        f"StepStatus should carry only its accumulator; found {sorted(fields)}. "
        "Anything else belongs in RunInputs or an artefact."
    )
