#!/usr/bin/env python
"""Monotonic lint/type ceilings for the active surface (Arc A3 — resolves D-006).

D-006 asked whether the advisory checks should be burned down or promoted to
blocking, and went unanswered long enough for both baselines to grow: ruff from
the recorded "~900" to **1,244**, and `make typecheck` from the recorded "~17"
to **63** on its existing target. An advisory gate that diverges is not a gate.

The answer taken here is a third option: **promote to blocking as a ceiling.**
Each gated path carries a high-water mark: the count may fall but never rise.
For **ruff**, whose counts are environment-stable, a ceiling left stale after an
improvement also fails — so the ratchet cannot silently slacken back into
advisory territory. For **mypy** it is reported instead (see the measurement note
below).

Why ceilings rather than a clean-up:

  * Big-bang fixing 115 ruff / 183 mypy errors inside `process/platform/**`
    means a large diff across `api/app.py` (9,533 lines) days before Arc B1
    decomposes that exact file. The diff would be thrown away.
  * `ruff --fix` would reorder imports in the live pipeline. That can only be
    signed off behind `make verify-repro`, which opens with `make clean` and so
    was not run locally.
  * Ceilings are monotonic, and every file B1 rewrites gets cleaned as a side
    effect of being rewritten.

Paths deliberately NOT gated: `tests/**`. Arc B3 deleted `app/` (which had 365
ruff errors) and the ~150 Dash-coupled test modules that dominated the test-tree
count, so the remaining test-tree debt is small and no longer has a known expiry
date — gating it is a reasonable future step rather than work with a built-in
throwaway.

The `ui/` half of the A3 ratchet is not ruff's or mypy's job — it is TypeScript,
held by `tsc -b` plus vitest in the `ui` CI job.

A note on measurement, learned the hard way (2026-08-18): the ruff counts are
stable across environments, but the mypy count is **toolchain-sensitive** — the
same source reports 252 under mypy 2.3.0 and 285 under 2.3.1. The first version
of this gate was calibrated in a working copy and would have failed on its first
CI run. mypy is therefore pinned in `pyproject.toml`, the ceiling is measured in a
clean checkout with a fresh install, and a below-ceiling mypy count is reported
rather than failed. Validate any change to these numbers in a fresh environment,
not in your working copy.

Usage: `python scripts/lint_ceilings.py [ruff|mypy|all]`
"""

from __future__ import annotations

import subprocess
import sys

# path -> maximum tolerated ruff errors. Measured 2026-08-18; ratcheted 2026-09-01.
# LOWER these when the real count drops. Never raise one.
RUFF_CEILINGS: dict[str, int] = {
    "process/platform": 85,
    "schema": 17,
    "analyses": 134,
}

# mypy --strict targets. Arc A3 dropped `app/callbacks/step1.py` from this target
# — it was clean, but its presence implied the type gate covered the shipping
# surface when `process/platform` was absent. B3 has since deleted it outright.
MYPY_TARGETS: list[str] = [
    "analyses/",
    "process/monte_carlo.py",
    "process/platform",
    "schema",
]
# Measured under the PINNED toolchain (mypy==2.3.1, per pyproject dev extras)
# in a clean checkout with a fresh install. A working copy still on mypy 2.3.0
# reports 252 for identical source — which is why mypy is pinned, and why a
# below-ceiling mypy count is reported but NOT failed (see check_mypy).
MYPY_CEILING = 274


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def check_ruff() -> tuple[list[str], list[str]]:
    failures: list[str] = []
    slack: list[str] = []
    print("ruff")
    print(f"  {'path':22}{'actual':>8}{'ceiling':>9}")
    for path, ceiling in RUFF_CEILINGS.items():
        out = _run(["ruff", "check", "--output-format", "concise", path]).stdout
        actual = len([ln for ln in out.splitlines() if ": " in ln and ln.startswith(path)])
        flag = "OK"
        if actual > ceiling:
            flag = "OVER"
            failures.append(
                f"  ruff {path}: {actual} exceeds ceiling {ceiling}. "
                f"Fix the {actual - ceiling} new error(s); do not raise the ceiling."
            )
        elif actual < ceiling:
            flag = "IMPROVED"
            slack.append(f"  ruff {path}: now {actual} (ceiling {ceiling}) — lower it to {actual}.")
        print(f"  {path:22}{actual:>8}{ceiling:>9}  {flag}")
    return failures, slack


def check_mypy() -> tuple[list[str], list[str]]:
    failures: list[str] = []
    slack: list[str] = []
    proc = _run(["mypy", "--strict", *MYPY_TARGETS])
    out = proc.stdout
    actual: int | None = None
    for line in out.splitlines():
        if line.startswith("Found ") and " error" in line:
            actual = int(line.split()[1])
        elif line.startswith("Success"):
            actual = 0
    print("\nmypy --strict")
    print(f"  {'target':22}{'actual':>8}{'ceiling':>9}")
    if proc.returncode not in (0, 1) or actual is None:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        detail_text = detail[0] if detail else "no output"
        print(f"  {'active surface':22}{'--':>8}{MYPY_CEILING:>9}  ERROR")
        failures.append(
            "  mypy did not produce a valid completion summary "
            f"(exit {proc.returncode}): {detail_text}"
        )
        return failures, slack
    flag = "OK"
    if actual > MYPY_CEILING:
        flag = "OVER"
        failures.append(
            f"  mypy: {actual} exceeds ceiling {MYPY_CEILING}. "
            f"Fix the {actual - MYPY_CEILING} new error(s); do not raise the ceiling."
        )
    elif actual < MYPY_CEILING:
        # Reported, not failed. Unlike ruff, the mypy count shifts with the
        # type-checker and stub versions, so a lower local number usually means
        # a toolchain skew rather than a real improvement. Failing here would
        # make the gate unrunnable on any environment that has not re-synced.
        # Run `make setup` to align, then lower the ceiling deliberately.
        flag = "BELOW (informational)"
        print(f"  {'active surface':22}{actual:>8}{MYPY_CEILING:>9}  {flag}")
        print(
            f"  note: {MYPY_CEILING - actual} fewer errors than the ceiling. If this is a real\n"
            f"        improvement (not a toolchain skew), lower MYPY_CEILING to {actual}."
        )
        return failures, slack
    print(f"  {'active surface':22}{actual:>8}{MYPY_CEILING:>9}  {flag}")
    return failures, slack


def main() -> int:
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    failures: list[str] = []
    slack: list[str] = []
    if which in ("ruff", "all"):
        f, s = check_ruff()
        failures += f
        slack += s
    if which in ("mypy", "all"):
        f, s = check_mypy()
        failures += f
        slack += s

    if slack:
        print("\nCeilings are stale — the ratchet must be tightened:")
        print("\n".join(slack))
    if failures:
        print("\nCEILING EXCEEDED:")
        print("\n".join(failures))
        return 1
    if slack:
        return 1

    print("\nlint ceilings passed: no regression on the active surface.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
