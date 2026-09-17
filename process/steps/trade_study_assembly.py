"""Step 6.1 — merge the deorbit artefact into the trade study (D-06).

This write used to live inside the deorbit step, and that was the whole problem.
The deorbit step computes its budget from the mission alone; it consumed nothing
from `trade_study.json` and merely appended a `deorbit` key to it. But appending
requires the file to exist, so the trade engine had to run first — which forced
the trade engine ahead of the entry corridor, and the corridor behind the sweep.
That transitive ordering is what made ANALYSIS-SPEC §3.3-3.6 unsatisfiable in
place (TD-054): the sweep needed corridor heat loads produced two steps later.

Separating the *computation* from the *publication* removes the constraint. The
deorbit step now returns a value its consumers receive directly (the corridor step
already took it that way), and this step publishes it once the trade engine has
created the file it belongs in.

Not yet a full assembly that owns `trade_study.json`. Three other steps still
append to it — the launch-vehicle trade, the propulsion trade, and the trade cost
step — so ADR-0006 rule 2 (exactly one writer per output) remains open for this
file. What changed is that the ordering is now driven by declared dependencies
rather than by which step happened to create the file first.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from process.steps.state import StepStatus

_TRADE_STUDY_PATH = Path("outputs/trade_study.json")


def merge_deorbit_into_trade_study(
    deorbit_results: dict[str, Any],
    status: StepStatus,
    *,
    path: Path = _TRADE_STUDY_PATH,
) -> None:
    """Write `deorbit` into the trade study, creating a stub if it is absent.

    The absent-file case is retained from the original inline block (Pitfall 5):
    when the trade engine is skipped because no design point is feasible, the
    deorbit budget is still real evidence and is published on its own.
    """
    if not deorbit_results:
        status.report("trade_study_assembly", "skipped")
        return

    try:
        existing: dict[str, Any] = {}
        if path.exists():
            try:
                existing = json.loads(path.read_text())
            except json.JSONDecodeError as json_err:
                # Corrupt file — log clearly and overwrite with a stub rather than
                # silently dropping deorbit data (CR-03).
                print(
                    f"[trade_study] WARNING: trade_study.json is malformed "
                    f"({json_err}); overwriting with deorbit-only stub."
                )
                existing = {}
        existing["deorbit"] = deorbit_results
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(existing, indent=2))
        status.report("trade_study_assembly", "pass")
    except Exception as exc:
        print(f"Trade study assembly error: {exc}")
        status.report("trade_study_assembly", "error")
