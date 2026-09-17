#!/usr/bin/env python
"""Prove the pipeline does not read hidden state out of `outputs/` (Arc C3).

`make verify-repro` cannot detect this class of defect. It runs `make clean`
before **both** runs, so both are cold and agree with each other even when a
warm run would differ. `make verify-scenario-baseline` drives `PlatformRunner`
directly and never exercises `make run` at all. So the filesystem was an
undeclared input to the pipeline, and nothing checked it.

That is not hypothetical. Arc C3 found `visibility.json` differing across 40
leaves between a cold and a warm run: `analyses.astrodynamics.visibility` read
`outputs/entry_corridor.json` for RF blackout windows with a "graceful fallback
if absent", so a cold run silently omitted blackout intervals — overstating
contact windows — while a warm run picked up the *previous* run's file.

This gate runs the pipeline cold, then warm, and compares. Any difference means a
step is reading state that a previous run left behind.

    make verify-cold-warm

Two full pipeline runs, ~2:06 each. Excluded from the comparison are the three
outputs that are not byte-stable across two identical runs — the same exclusions
`verify-repro` applies, for the same reason.
"""

from __future__ import annotations

import hashlib
import pathlib
import subprocess
import sys

# Not byte-stable between two identical runs, so they cannot distinguish a
# hidden-state read from ordinary run-to-run variation.
_EXCLUDED = {
    "jacobian_cache.json",
    "run_manifest.json",
    "whiteboard_export.json",
    "repro_baseline.json",
}

_OUTPUTS = pathlib.Path("outputs")


def _hash_outputs() -> dict[str, str]:
    digests: dict[str, str] = {}
    for path in sorted(_OUTPUTS.iterdir()):
        if not path.is_file() or path.suffix not in {".json", ".parquet"}:
            continue
        if path.name in _EXCLUDED:
            continue
        digests[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return digests


def _run(*args: str) -> None:
    result = subprocess.run(["make", *args], check=False)
    if result.returncode != 0:
        raise SystemExit(f"`make {' '.join(args)}` failed with {result.returncode}")


def _compare_outputs(
    cold: dict[str, str], warm: dict[str, str]
) -> tuple[list[str], list[str], list[str]]:
    """Return changed, cold-only, and warm-only comparable output names."""
    shared = set(cold) & set(warm)
    divergent = sorted(name for name in shared if cold[name] != warm[name])
    return divergent, sorted(set(cold) - set(warm)), sorted(set(warm) - set(cold))


def main() -> int:
    workers = sys.argv[1] if len(sys.argv) > 1 else "4"

    print("=== cold run (outputs/ cleaned) ===")
    _run("clean")
    _run("run", f"WORKERS={workers}")
    cold = _hash_outputs()

    print("\n=== warm run (outputs/ left in place) ===")
    _run("run", f"WORKERS={workers}")
    warm = _hash_outputs()

    if not cold:
        raise SystemExit("no comparable outputs were produced; is `make run` working?")

    divergent, cold_only, warm_only = _compare_outputs(cold, warm)

    print(f"\ncompared {len(set(cold) | set(warm))} deterministic outputs")
    if divergent or cold_only or warm_only:
        print("\nCOLD/WARM DIVERGENCE — the pipeline is reading hidden state:")
        for name in divergent:
            print(f"  ~ {name}")
        for name in cold_only:
            print(f"  - {name} (absent from the warm run)")
        for name in warm_only:
            print(f"  + {name} (absent from the cold run)")
        print(
            "\nA step is consuming an artefact a *previous* run left in outputs/. Pass the\n"
            "value from the producing step instead of reading the file (ADR-0006 rule 3).\n"
            "To see what changed, diff the two files across a `make clean` boundary."
        )
        return 1

    print("no divergence: outputs/ is not an input to the pipeline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
