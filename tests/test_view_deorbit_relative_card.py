"""View-layer tests for the EIP Relative Velocity metric card (Phase 14 gap B).

Phase 25 Plan 25-05 resolution
------------------------------
The `_subtab_deorbit_trade` helper (Stage_Ride-focused) was removed when
`app/views/technology_requirements.py` was rewritten as the Sections A–E
scrolling document (Plan 25-04). Plan 25-05 reintroduced the deorbit
content as `_subtab_d1_propulsion`, but that helper is **Hosted_IOD only**
— it is one of the four `dbc.Tab` children of Section D, which the view
explicitly returns a placeholder_card for when `active_concept != "Hosted_IOD"`.

The original test class (preserved in git at commit ``fa0e7bd``) was
exclusively a Stage_Ride exercise — it constructed a Stage_Ride mission
fixture, called the helper with `active_concept="Stage_Ride"`, and
asserted the EIP Relative Velocity metric card content. Since the
A–E rewrite **retired Stage_Ride from this view entirely** (Stage_Ride
uses `app/views/system_requirements_view.py` instead, which has its own
deorbit trade content via `_subtab_deorbit_trade` heritage in that module),
the test as-written cannot be revived against the new helper.

This is a permanent legitimate skip — the legacy test's invariants have
been moved out of this module's responsibility. Equivalent coverage for
Hosted_IOD propulsion content lives in
`tests/test_view_technology_requirements.py` (Plan 25-05 Section D
tests). Stage_Ride EIP-relative-velocity card coverage, if needed, is
maintained by the Stage_Ride test suite for `system_requirements_view`.
"""
from __future__ import annotations

import pytest

pytest.skip(
    "Phase 25 retired Stage_Ride deorbit subtab from technology_requirements.py — "
    "Stage_Ride uses system_requirements_view.py for that flow. The original test "
    "class was a Stage_Ride fixture exclusively; equivalent Hosted_IOD propulsion "
    "coverage now lives in tests/test_view_technology_requirements.py "
    "(Section D1 tests). Permanent legitimate skip.",
    allow_module_level=True,
)
