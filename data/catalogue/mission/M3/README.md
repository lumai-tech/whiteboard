# data/catalogue/mission/M3/

M3 (Full Mission) supplementary Mission Design content. **Empty in Phase 27** — canonical M3 attributes live in `MISSION.yaml` under `mission_block.M3` (with three variants: `primary_commercial_bus`, `in_house_bus`, `tug`).

Populated in **Phase 33** with shared M3 content under `_shared/` and variant-specific overrides under `primary_commercial_bus/`, `in_house_bus/`, `tug/` siblings. The loader will merge `_shared/ + <variant>/` with the variant overriding shared values.

This README sits alongside the three M3 variant subdirectories. Variant-invariant content goes in `_shared/`; this file is the M3-root marker only.
