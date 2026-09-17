# Recovery-targeting evidence

This directory contains reviewed, immutable evidence packages that the Platform
API loads by default. They are inputs to presentation, not ordinary pipeline
outputs and are never recomputed during a normal platform run.

`site-vehicle-screening-v1.json` is the current synthetic site × vehicle
screening package. It contains the complete 720-cell, two-site campaign and has
SHA-256 `ba9008bc3c22e25d78ad16278ba6488031f3e1778e9cb55faf64cf8d50014383`.
It remains synthetic screening evidence: it is neither a launch opportunity nor
a containment claim.

To regenerate it after a reviewed input or method change, run:

```sh
make refresh-recovery-targeting-evidence
```

Review the resulting hash and evidence changes before committing. Normal users
should use `make run-platform-api` or `make dev`; no extra path is required.
