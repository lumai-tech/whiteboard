"""The single writer of `outputs/solution_space.parquet` (TD-055).

Before Arc C5 the parquet had **four** writers: the sweep wrote it, the hosted TPS
enrichment rewrote the hosted rows, the trade engine wrote `maut_score` back, and
the Step 11 cost injection added the `cost_*` columns. Three separate steps then
re-read it off disk to get the previous writer's work.

That is the shape ADR-0006 rule 2 forbids, and it is the shape that produced
TD-054: when a file is the medium of exchange between steps, the *order* the steps
happen to run in becomes load-bearing and invisible, and a step that runs too early
silently reads either nothing or a previous run's data.

The decision (ADR-0006, Arc C5) is that `solution_space.parquet` is a **published
artefact, written once**, not a working table. The enrichment chain passes DataFrames
in memory and this step performs the one write, after the last producer.

So the invariant is not "one write per run" as a tidiness rule — it is that the file
cannot be a channel for inter-step communication, because nothing reads it during the
run at all. Post-run consumers (the API, `gate_readiness`, scripts) read the finished
file, which is what it is for.

Column order is preserved rather than re-projected onto `SOLUTION_SPACE_SCHEMA`:
Step 11 legitimately appends `label`, `cost_milestone_overlay_GBP` and
`nre_total_GBP`, which are not schema members, and re-projecting would silently drop
them.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from schema.solution_space_schema import SOLUTION_SPACE_SCHEMA

if TYPE_CHECKING:  # pragma: no cover - typing only
    import pandas as pd

    from process.steps.state import StepStatus

_PARQUET_PATH = Path("outputs/solution_space.parquet")


class SolutionSpacePublicationError(RuntimeError):
    """The solution space cannot be published as valid evidence."""


def invalidate_solution_space(*, path: Path = _PARQUET_PATH) -> None:
    """Remove a prior publication before beginning a new solution-space chain.

    A failed run must not leave a previous run's evidence available under the
    canonical output path.  The target is deliberately explicit and narrow:
    this is not a general output-directory cleanup.
    """
    path.unlink(missing_ok=True)


def publish_solution_space(
    df: pd.DataFrame | None,
    status: StepStatus,
    *,
    path: Path = _PARQUET_PATH,
) -> None:
    """Write the completed solution space exactly once.

    Fails closed. An absent or empty frame at this point means the sweep chain did
    not complete, and writing nothing is better than leaving a previous run's file
    in place to be read as though it were this run's evidence — the precise defect
    class `make verify-cold-warm` exists to catch.
    """
    if df is None or df.empty:
        invalidate_solution_space(path=path)
        status.report("solution_space_publication", "error")
        raise SolutionSpacePublicationError(
            "no solution-space rows to publish; the sweep chain did not complete"
        )

    missing = [column for column in SOLUTION_SPACE_SCHEMA if column not in df.columns]
    if missing:
        invalidate_solution_space(path=path)
        status.report("solution_space_publication", "error")
        raise SolutionSpacePublicationError(
            f"SOLUTION_SPACE_SCHEMA columns missing at publication: {missing}"
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)
    feasible_count = int(df["feasible"].sum())
    print(
        f"Solution space published: {path} "
        f"({len(df)} rows, {feasible_count} feasible, {len(df.columns)} columns)"
    )
    status.report("solution_space_publication", "pass")
