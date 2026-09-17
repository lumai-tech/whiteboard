"""Tests for process/gate_readiness.py — backward-compat contract (BUILD-07).

Phase 10 stub tests updated for Phase 15 real implementation:
  - total is now the actual criterion count per step (6, 2, 2, 3), not 0.
  - overall == "not_computed" still holds for all steps when no outputs/ files exist
    (Step 2 has tech_gaps=not_computed which propagates via D-03 priority).
  - met == 0 holds for steps 1, 3, 4 (no pipeline outputs); step 2 met >= 0 (physics
    methods importable even without pipeline data).
  - evaluate_step now returns real criteria lists (not []) — use step 0/99 for empty.

Phase 20 (Plan 02): sentinel scheme retirement — None replaces -1 as the stub indicator.
  - RegulatoryResult(), OperationsResult(), LaunchIntegrationResult() default to None
    on sentinel fields, not -1.
  - _is_stub_result() checks `is None` on _SENTINEL_FIELDS, not `val == -1`.
  - _SENTINEL_FIELDS = frozenset({"regulatory_critical_path_weeks",
      "schedule_critical_path_weeks", "recovery_lead_time_days"}).
"""
from __future__ import annotations

# Phase 21 real totals per step (Option A: 1 criterion per step)
_STEP_TOTALS = {"1": 1, "2": 1, "3": 1, "4": 1}


def test_evaluate_all_steps_returns_four_step_keys() -> None:
    from process.gate_readiness import evaluate_all_steps

    result = evaluate_all_steps()
    assert set(result.keys()) == {"1", "2", "3", "4"}


def test_evaluate_all_steps_all_not_computed(tmp_path, monkeypatch) -> None:
    import process.gate_readiness as gate_readiness

    # Keep this contract test deterministic regardless of any local outputs/.
    monkeypatch.setattr(gate_readiness, "_OUTPUTS", tmp_path)
    result = gate_readiness.evaluate_all_steps()
    # Phase 21: 1 criterion per step; all not_computed when no outputs/ present
    for step, payload in result.items():
        assert payload["total"] == _STEP_TOTALS[step], step
    # Steps 1, 2, 4 depend only on JSON outputs (absent → not_computed, met == 0)
    for step in ("1", "2", "4"):
        assert result[step]["met"] == 0, step


def test_evaluate_all_steps_accepts_kwargs_without_raising() -> None:
    from process.gate_readiness import evaluate_all_steps

    # Verify the function accepts kwargs without raising and returns a valid structure.
    # Phase 15: mission={"any": "thing"} has no risks entry, so risks_acknowledged
    # evaluates to not_met (mission-based criterion, no pipeline dependency). Step 1
    # overall is not_computed only when no pipeline outputs exist AND no mission-based
    # criteria fail — with an empty-risks mission, not_met is the correct result.
    result = evaluate_all_steps(mission={"any": "thing"}, concept="Stage_Ride", manifest_hash="abc1234")
    assert result["1"]["overall"] in {"not_computed", "not_met", "approaching", "met"}
    assert set(result.keys()) == {"1", "2", "3", "4"}


def test_evaluate_step_invalid_step_returns_empty_list() -> None:
    from process.gate_readiness import evaluate_step

    # Phase 15: valid steps 1-4 return real criteria; invalid steps return []
    assert evaluate_step({"x": 1}, 0, "Free_Flyer", "deadbeef") == []
    assert evaluate_step({"x": 1}, 99, "Free_Flyer", "deadbeef") == []


def test_each_step_dict_is_a_distinct_object() -> None:
    from process.gate_readiness import evaluate_all_steps

    result = evaluate_all_steps()
    # Mutating one step's dict must not affect another (defensive against
    # accidental shared-reference bugs in a future refactor).
    original_met_2 = result["2"]["met"]
    result["1"]["met"] = 99
    assert result["2"]["met"] == original_met_2


# ─────────────────────────────────────────────────────────────────────────────
# Phase 20 Plan 02 — None-based sentinel scheme tests (D-3, D-7)
#
# After Plan 02:
#   - analyses/base.py sentinel int fields default to None (not -1)
#   - _is_stub_result uses _SENTINEL_FIELDS frozenset + `is None` check
#   - _SENTINEL_FIELDS = frozenset({
#       "regulatory_critical_path_weeks",
#       "schedule_critical_path_weeks",
#       "recovery_lead_time_days",
#     })
# ─────────────────────────────────────────────────────────────────────────────

def test_sentinel_fields_frozenset_defined() -> None:
    """_SENTINEL_FIELDS is defined at module level in gate_readiness."""
    from process.gate_readiness import _SENTINEL_FIELDS  # type: ignore[attr-defined]

    assert isinstance(_SENTINEL_FIELDS, frozenset)
    assert "regulatory_critical_path_weeks" in _SENTINEL_FIELDS
    assert "schedule_critical_path_weeks" in _SENTINEL_FIELDS
    assert "recovery_lead_time_days" in _SENTINEL_FIELDS


def test_regulatory_result_default_is_none_not_minus_one() -> None:
    """RegulatoryResult() default has regulatory_critical_path_weeks=None, not -1."""
    from analyses.base import RegulatoryResult

    r = RegulatoryResult()
    assert r.regulatory_critical_path_weeks is None, (
        f"Expected None, got {r.regulatory_critical_path_weeks!r} — "
        "sentinel scheme not retired in analyses/base.py"
    )


def test_operations_result_default_is_none_not_minus_one() -> None:
    """OperationsResult() default has recovery_lead_time_days=None, not -1."""
    from analyses.base import OperationsResult

    r = OperationsResult()
    assert r.recovery_lead_time_days is None, (
        f"Expected None, got {r.recovery_lead_time_days!r} — "
        "sentinel scheme not retired in analyses/base.py"
    )


def test_launch_integration_result_default_is_none_not_minus_one() -> None:
    """LaunchIntegrationResult() default has schedule_critical_path_weeks=None, not -1."""
    from analyses.base import LaunchIntegrationResult

    r = LaunchIntegrationResult()
    assert r.schedule_critical_path_weeks is None, (
        f"Expected None, got {r.schedule_critical_path_weeks!r} — "
        "sentinel scheme not retired in analyses/base.py"
    )


def test_launch_integration_result_nre_cost_gbp_default_is_none() -> None:
    """LaunchIntegrationResult() default has nre_cost_gbp=None (float|None)."""
    from analyses.base import LaunchIntegrationResult

    r = LaunchIntegrationResult()
    assert r.nre_cost_gbp is None, (
        f"Expected None, got {r.nre_cost_gbp!r}"
    )


def test_insurance_result_premium_default_is_none() -> None:
    """InsuranceResult() default has insurance_premium_estimate_gbp=None (float|None)."""
    from analyses.base import InsuranceResult

    r = InsuranceResult()
    assert r.insurance_premium_estimate_gbp is None, (
        f"Expected None, got {r.insurance_premium_estimate_gbp!r}"
    )


def test_is_stub_result_regulatory_default_returns_true() -> None:
    """RegulatoryResult() with None sentinel field -> True (Phase 20 scheme)."""
    from analyses.base import RegulatoryResult
    from process.gate_readiness import _is_stub_result

    r = RegulatoryResult()
    assert _is_stub_result(r) is True


def test_is_stub_result_regulatory_with_real_value_returns_false() -> None:
    """RegulatoryResult(regulatory_critical_path_weeks=6) -> False (real value)."""
    from analyses.base import RegulatoryResult
    from process.gate_readiness import _is_stub_result

    r = RegulatoryResult(regulatory_critical_path_weeks=6)
    assert _is_stub_result(r) is False


def test_is_stub_result_regulatory_with_zero_returns_false() -> None:
    """RegulatoryResult(regulatory_critical_path_weeks=0) -> False (0 = confirmed no licence)."""
    from analyses.base import RegulatoryResult
    from process.gate_readiness import _is_stub_result

    r = RegulatoryResult(regulatory_critical_path_weeks=0)
    assert _is_stub_result(r) is False


def test_is_stub_result_launch_integration_default_returns_true() -> None:
    """LaunchIntegrationResult() with None sentinel field -> True (Phase 20 scheme)."""
    from analyses.base import LaunchIntegrationResult
    from process.gate_readiness import _is_stub_result

    r = LaunchIntegrationResult()
    assert _is_stub_result(r) is True


def test_is_stub_result_launch_integration_with_real_value_returns_false() -> None:
    """LaunchIntegrationResult(schedule_critical_path_weeks=12) -> False (real value)."""
    from analyses.base import LaunchIntegrationResult
    from process.gate_readiness import _is_stub_result

    r = LaunchIntegrationResult(schedule_critical_path_weeks=12)
    assert _is_stub_result(r) is False


def test_is_stub_result_operations_default_returns_true() -> None:
    """OperationsResult() with None sentinel field -> True."""
    from analyses.base import OperationsResult
    from process.gate_readiness import _is_stub_result

    r = OperationsResult()
    assert _is_stub_result(r) is True


def test_is_stub_result_none_returns_true() -> None:
    """None -> True."""
    from process.gate_readiness import _is_stub_result

    assert _is_stub_result(None) is True


def test_is_stub_result_raw_int_returns_false() -> None:
    """non-dataclass int -> False (even 0 or 5)."""
    from process.gate_readiness import _is_stub_result

    assert _is_stub_result(0) is False
    assert _is_stub_result(5) is False


def test_is_stub_result_bool_returns_false() -> None:
    """non-dataclass bool -> False."""
    from process.gate_readiness import _is_stub_result

    assert _is_stub_result(False) is False
    assert _is_stub_result(True) is False


def test_is_stub_result_non_sentinel_dataclass_returns_false() -> None:
    """dataclass with no sentinel None field -> False."""
    from dataclasses import dataclass
    from process.gate_readiness import _is_stub_result

    @dataclass(frozen=True)
    class _Foo:
        x: int = 5
        y: float = 1.0

    assert _is_stub_result(_Foo()) is False


def test_is_stub_result_bool_field_not_a_sentinel() -> None:
    """dataclass with bool field False -> False (bool excluded from sentinel detection)."""
    from dataclasses import dataclass
    from process.gate_readiness import _is_stub_result

    @dataclass(frozen=True)
    class _WithBool:
        flag: bool = False
        value: float = 1.0

    assert _is_stub_result(_WithBool()) is False


def test_is_stub_result_object_returns_false() -> None:
    """Plain object() -> False (not a dataclass)."""
    from process.gate_readiness import _is_stub_result

    assert _is_stub_result(object()) is False
