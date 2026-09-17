"""Guards for TD-055: `solution_space.parquet` is published once, never exchanged.

Before Arc C5 the parquet had four writers — the sweep, the hosted TPS enrichment,
the trade engine (writing `maut_score` back) and the Step 11 cost injection — and
three steps re-read it off disk to collect the previous writer's work.

That is the shape ADR-0006 rule 2 forbids, and it is the shape that produced
TD-054. When a file is the medium of exchange between steps, the order the steps
happen to run in becomes load-bearing and invisible: a step scheduled too early
reads either nothing (cold) or a previous run's data (warm), and neither failure is
visible in the code at the read site.

The decision is that the parquet is a **published artefact written once**, with the
enrichment chain passing DataFrames in memory. So the invariant these tests defend
is not "one write per run" as tidiness — it is that **nothing reads the file during
the run**, which is what makes the ordering non-load-bearing.

Post-run consumers (the API, `gate_readiness`, scripts) read the finished file.
That is what it is for, and those reads are not constrained here.
"""

from __future__ import annotations

import ast
import pathlib

import pandas as pd
import pytest

from process.steps.solution_space_publication import (
    SolutionSpacePublicationError,
    invalidate_solution_space,
    publish_solution_space,
)
from process.steps.state import StepStatus
from schema.solution_space_schema import SOLUTION_SPACE_SCHEMA

_RUN_MODULE = pathlib.Path("process/run.py")
_PUBLICATION_MODULE = pathlib.Path("process/steps/solution_space_publication.py")


def _frame(rows: int = 2) -> pd.DataFrame:
    """A minimal frame carrying every schema column."""
    return pd.DataFrame(
        [{column: 0.0 for column in SOLUTION_SPACE_SCHEMA} for _ in range(rows)]
    ).assign(feasible=True)


# ---------------------------------------------------------------------------
# One writer
# ---------------------------------------------------------------------------


def test_only_the_publication_step_writes_a_parquet() -> None:
    """Any other `to_parquet` in `process/` is a second writer by definition."""
    writers = sorted(
        path
        for path in pathlib.Path("process").rglob("*.py")
        if ".to_parquet(" in path.read_text()
    )
    assert writers == [_PUBLICATION_MODULE], (
        f"parquet writers found in {writers}; expected only {_PUBLICATION_MODULE}. "
        "A second writer makes the file a channel between steps, which is how the "
        "run order becomes load-bearing and invisible (TD-054, TD-055)."
    )


@pytest.mark.parametrize(
    "module",
    [
        pathlib.Path("process/solution_space.py"),
        pathlib.Path("process/steps/hosted_enrichment.py"),
        pathlib.Path("process/trade_engine.py"),
    ],
)
def test_chain_producers_neither_read_nor_write_the_parquet(module: pathlib.Path) -> None:
    """Each producer takes a frame and returns one; the file is not involved."""
    source = module.read_text()
    code = "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("#")
    )
    assert ".to_parquet(" not in code, f"{module} writes the parquet"
    assert "read_parquet(" not in code, (
        f"{module} reads the parquet. It receives the frame as a value — reading it "
        "back would reintroduce the ordering coupling TD-055 removed."
    )


def test_step_eleven_does_not_touch_the_parquet_file() -> None:
    """The cost injection is the last producer, not a reader-modifier-writer."""
    source = _RUN_MODULE.read_text()
    segment = source.split("# Step 11: Cost column injection")[1].split(
        "publish_solution_space"
    )[0]
    code = "\n".join(
        line for line in segment.splitlines() if not line.lstrip().startswith("#")
    )
    assert "read_parquet" not in code and ".to_parquet(" not in code, (
        "Step 11 reads or writes solution_space.parquet again; it should extend the "
        "in-memory frame and let the publication step write once."
    )


# ---------------------------------------------------------------------------
# Ordering: publication follows every producer and precedes the manifest
# ---------------------------------------------------------------------------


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


def test_publication_follows_every_producer_in_the_chain() -> None:
    tree = ast.parse(_RUN_MODULE.read_text())
    order = [
        "run_sweep",
        "run_hosted_tps_enrichment_step",
        "run_trade_engine",
        "publish_solution_space",
    ]
    lines = [_call_line(tree, name) for name in order]
    assert lines == sorted(lines), (
        "the parquet is published before a producer has finished: "
        + ", ".join(f"{n}@{ln}" for n, ln in zip(order, lines, strict=True))
    )


def test_publication_precedes_the_run_manifest_hashing() -> None:
    """The manifest must hash this run's file, not the previous run's.

    With a single deferred write this stops being incidental: if publication moved
    after the manifest, the manifest would hash a stale or absent artefact.
    """
    source = _RUN_MODULE.read_text()
    publish_at = source.index("publish_solution_space(df_sweep")
    manifest_at = source.index('"outputs/solution_space.parquet",')
    assert publish_at < manifest_at, (
        "run_manifest.json hashes solution_space.parquet before it is published, so "
        "the manifest would describe a previous run's artefact."
    )


def test_step_eleven_hands_its_frame_to_the_publication() -> None:
    """The cost columns must reach the published file.

    Step 11 rebinds `df_sweep`; if that assignment were dropped, publication would
    write the pre-cost frame and the `cost_*` columns would vanish silently.
    """
    source = _RUN_MODULE.read_text()
    segment = source.split("# Step 11: Cost column injection")[1].split(
        "publish_solution_space"
    )[0]
    assert "df_sweep = _df_ss" in segment, (
        "Step 11 no longer hands its enriched frame back to `df_sweep`, so the "
        "cost columns would not reach the published parquet."
    )


def test_pipeline_passes_the_frame_to_requirements_generation() -> None:
    """The retained post-run fallback must not become a same-run file read.

    Asserted against the call's arguments rather than a formatted source line: the
    original exact-string form broke the moment the call gained a third argument
    and wrapped, which is a brittleness this file should not carry.
    """
    tree = ast.parse(_RUN_MODULE.read_text())
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "run_requirements_gen"
    ]
    assert calls, "expected a run_requirements_gen() call in process/run.py"
    for call in calls:
        rendered = {ast.unparse(arg) for arg in call.args}
        assert "df_sweep" in rendered, (
            "the pipeline no longer passes its in-memory frame to requirements "
            "generation; that would make requirements_gen fall back to "
            f"solution_space.parquet mid-run. Args seen: {sorted(rendered)}"
        )


def test_pipeline_invalidates_old_evidence_and_aborts_on_trade_failure() -> None:
    """A failed ranking must not leave or publish a previous/unscored frame."""
    source = _RUN_MODULE.read_text()
    assert source.index("invalidate_solution_space()") < source.index("run_sweep("), (
        "the old solution-space publication must be invalidated before a new chain starts"
    )
    trade_segment = source.split("if df_sweep is not None and df_sweep[\"feasible\"].any():")[
        1
    ].split("# Step 6.1:")[0]
    assert "except Exception as exc:" in trade_segment and "raise" in trade_segment, (
        "a trade-engine error must abort before publication rather than allow the "
        "unscored frame to continue through the chain"
    )


# ---------------------------------------------------------------------------
# The publication step fails closed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("empty", [None, pd.DataFrame()])
def test_publication_refuses_to_publish_nothing(
    tmp_path: pathlib.Path, empty: pd.DataFrame | None
) -> None:
    """Leaving a previous run's file in place is worse than failing."""
    status = StepStatus(values={})
    target = tmp_path / "solution_space.parquet"
    _frame(rows=1).to_parquet(target, index=False)
    with pytest.raises(SolutionSpacePublicationError, match="did not complete"):
        publish_solution_space(empty, status, path=target)
    assert status.values["solution_space_publication"] == "error"
    assert not target.exists()


def test_publication_rejects_a_frame_missing_schema_columns(
    tmp_path: pathlib.Path,
) -> None:
    status = StepStatus(values={})
    target = tmp_path / "solution_space.parquet"
    _frame(rows=1).to_parquet(target, index=False)
    incomplete = _frame().drop(columns=[SOLUTION_SPACE_SCHEMA[0]])
    with pytest.raises(SolutionSpacePublicationError, match="columns missing"):
        publish_solution_space(incomplete, status, path=target)
    assert not target.exists()


def test_invalidation_removes_only_the_explicit_publication_path(
    tmp_path: pathlib.Path,
) -> None:
    target = tmp_path / "solution_space.parquet"
    sibling = tmp_path / "other-output.json"
    _frame(rows=1).to_parquet(target, index=False)
    sibling.write_text("preserve")

    invalidate_solution_space(path=target)

    assert not target.exists()
    assert sibling.read_text() == "preserve"


def test_publication_writes_once_and_preserves_extra_columns(
    tmp_path: pathlib.Path,
) -> None:
    """Step 11 appends non-schema columns; re-projecting would drop them."""
    status = StepStatus(values={})
    target = tmp_path / "solution_space.parquet"
    frame = _frame().assign(label="baseline", nre_total_GBP=1.0)
    publish_solution_space(frame, status, path=target)

    assert status.values["solution_space_publication"] == "pass"
    written = pd.read_parquet(target)
    assert "label" in written.columns
    assert "nre_total_GBP" in written.columns
    assert list(written.columns) == list(frame.columns)
    # No index leaked into the data — the frame's index is never evidence.
    assert list(written.columns).count("index") == 0


def test_publication_does_not_write_the_index_as_a_parquet_field(
    tmp_path: pathlib.Path,
) -> None:
    """A non-contiguous index must not be persisted as a field.

    Step 11 filters `programme_sweep` rows without resetting the index, so the frame
    reaching publication can carry gaps. Writing with the pandas default emits such
    an index as a real `__index_level_0__` column, changing the published schema.

    Checked against the Arrow schema deliberately: `pd.read_parquet` restores a
    written index *as the index*, so comparing `DataFrame.columns` after a
    round-trip cannot see the extra field and would pass either way.
    """
    import pyarrow.parquet as pq

    status = StepStatus(values={})
    target = tmp_path / "solution_space.parquet"
    gapped = _frame(rows=4).drop(index=[1, 2])
    publish_solution_space(gapped, status, path=target)

    schema = pq.read_schema(target)
    assert not [name for name in schema.names if name.startswith("__index_level")], (
        f"the frame index was persisted as a parquet field: {schema.names}. "
        "Publish with index=False; the row index is not evidence."
    )
    assert schema.pandas_metadata["index_columns"] == []
    assert len(pd.read_parquet(target)) == 2
