"""Phase 28 / Plan 08 — System Design sub-views + dispatcher integration tests.

SUPERSEDED by Phase 29 (Plan 29-09): the 8-sub-view structure was collapsed to
3 (Functional / Logical / Physical) and the 8 builder modules moved under
app/views/system_design/_archive_phase28/. The runtime smoke + width +
single-writer gates this file enforced are re-covered by:

  - tests/views/test_system_design_v2_functional.py
  - tests/views/test_system_design_v2_logical.py
  - tests/views/test_system_design_v2_physical.py
  - tests/test_phase29_archive_isolation.py
  - tests/test_navigation_e2e.py::TestSystemDesignV2

This module is skipped at collection time so pytest does not fail on the
ImportError from the 5 archived-only builder symbols
(build_allocations_view, build_boundaries_view, build_djf_register_view,
build_interfaces_view, build_modes_view) which have no v2 equivalent.
Phase 30+ may delete this file entirely once the archive is removed.
"""
from __future__ import annotations

import pytest

pytest.skip(
    "Phase 28 baseline — superseded by Phase 29-09 (3-sub-view structure). "
    "See tests/views/test_system_design_v2_*.py for the v2 coverage.",
    allow_module_level=True,
)
