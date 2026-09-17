from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from process.export import ExportPayloadV4

_REQUIRED_TOP_LEVEL = (
    "schema_version",
    "timestamp_utc",
    "snapshot_hash",
    "trusted_picture",
    "this_lap",
    "blockers",
    "gate_readiness",
    "external_dependencies",
    "architecture_budgets",
)

_REQUIRED_TRUSTED_PICTURE = (
    "selected_scenario",
    "nominal_total_mass_kg",
    "physics_feasible",
    "open_cells",
    "closed_cells",
    "gate_status",
)

_REQUIRED_ARCH_BUDGET_KEYS = (
    "mass_budget",
    "power_budget",
    "link_budget",
    "conops_segments",
    "cog_budget",
    "thermal_budget",
    "pointing_budget",
    "volume_budget",
    "entry_analysis",
)

_ALLOWED_GATE_STATUSES = {"CLOSED", "OPEN", "NOT_APPLICABLE", "NOT_ASSESSED"}

_DELTA_SELECTED_SCENARIO = "selected_scenario_differs"
_DELTA_ARCH_BUDGET_KEYS = "architecture_budgets_keyset_differs"
_DELTA_EXTERNAL_DEPS_COUNT = "external_dependencies_count_differs"
_DELTA_BLOCKERS_COUNT = "blockers_count_differs"
_DELTA_THIS_LAP_COUNT = "this_lap_count_differs"
_DELTA_GATE_STATUS_VECTOR = "gate_readiness_status_vector_differs"
_DELTA_TRUSTED_PICTURE_COUNTS = "trusted_picture_open_closed_counts_differ"
_DELTA_TRUSTED_PICTURE_PHYSICS = "trusted_picture_physics_feasible_differs"

_DEFAULT_ALLOWED_SEMANTIC_DELTAS = {
    _DELTA_SELECTED_SCENARIO,
    _DELTA_ARCH_BUDGET_KEYS,
    _DELTA_EXTERNAL_DEPS_COUNT,
    _DELTA_BLOCKERS_COUNT,
    _DELTA_THIS_LAP_COUNT,
    _DELTA_GATE_STATUS_VECTOR,
    _DELTA_TRUSTED_PICTURE_COUNTS,
    _DELTA_TRUSTED_PICTURE_PHYSICS,
}


def _load_json(path: Path | str) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text())
    if not isinstance(payload, dict):
        msg = f"{path} is not a JSON object"
        raise ValueError(msg)
    return payload


def _validate_v4_contract(payload: dict[str, Any], *, label: str, mismatches: list[str]) -> None:
    try:
        ExportPayloadV4(**payload)
    except Exception as exc:  # noqa: BLE001
        mismatches.append(f"{label}: invalid ExportPayloadV4 contract ({type(exc).__name__}: {exc})")


def _validate_shape(payload: dict[str, Any], *, label: str, mismatches: list[str]) -> None:
    for key in _REQUIRED_TOP_LEVEL:
        if key not in payload:
            mismatches.append(f"{label}: missing top-level key '{key}'")

    if payload.get("schema_version") != "4.0":
        mismatches.append(f"{label}: schema_version is not '4.0'")

    trusted_picture = payload.get("trusted_picture")
    if not isinstance(trusted_picture, dict):
        mismatches.append(f"{label}: trusted_picture must be a dict")
    else:
        for key in _REQUIRED_TRUSTED_PICTURE:
            if key not in trusted_picture:
                mismatches.append(f"{label}: trusted_picture missing '{key}'")

    gate_readiness = payload.get("gate_readiness")
    if not isinstance(gate_readiness, list):
        mismatches.append(f"{label}: gate_readiness must be a list")
    else:
        for idx, row in enumerate(gate_readiness):
            if not isinstance(row, dict):
                mismatches.append(f"{label}: gate_readiness[{idx}] must be a dict")
                continue
            status = row.get("status")
            if status not in _ALLOWED_GATE_STATUSES:
                mismatches.append(
                    f"{label}: gate_readiness[{idx}] has invalid status '{status}'"
                )

    budgets = payload.get("architecture_budgets")
    if not isinstance(budgets, dict):
        mismatches.append(f"{label}: architecture_budgets must be a dict")
    elif not budgets:
        mismatches.append(f"{label}: architecture_budgets must not be empty")
    else:
        for arch_key, arch_budget in budgets.items():
            if not isinstance(arch_budget, dict):
                mismatches.append(f"{label}: architecture_budgets['{arch_key}'] must be a dict")
                continue
            for key in _REQUIRED_ARCH_BUDGET_KEYS:
                if key not in arch_budget:
                    mismatches.append(
                        f"{label}: architecture_budgets['{arch_key}'] missing '{key}'"
                    )


def compare_canonical_and_platform_adapter(
    canonical_payload: dict[str, Any],
    platform_adapter_payload: dict[str, Any],
) -> list[str]:
    """Return list of shape/contract mismatches between canonical + adapter exports."""
    mismatches: list[str] = []
    _validate_v4_contract(canonical_payload, label="canonical", mismatches=mismatches)
    _validate_v4_contract(platform_adapter_payload, label="platform_adapter", mismatches=mismatches)
    _validate_shape(canonical_payload, label="canonical", mismatches=mismatches)
    _validate_shape(platform_adapter_payload, label="platform_adapter", mismatches=mismatches)
    return mismatches


def semantic_deltas(
    canonical_payload: dict[str, Any],
    platform_adapter_payload: dict[str, Any],
) -> list[str]:
    deltas: list[str] = []

    c_tp = canonical_payload.get("trusted_picture")
    a_tp = platform_adapter_payload.get("trusted_picture")
    if isinstance(c_tp, dict) and isinstance(a_tp, dict):
        if c_tp.get("selected_scenario") != a_tp.get("selected_scenario"):
            deltas.append(_DELTA_SELECTED_SCENARIO)
        if c_tp.get("physics_feasible") != a_tp.get("physics_feasible"):
            deltas.append(_DELTA_TRUSTED_PICTURE_PHYSICS)
        if (
            c_tp.get("open_cells") != a_tp.get("open_cells")
            or c_tp.get("closed_cells") != a_tp.get("closed_cells")
        ):
            deltas.append(_DELTA_TRUSTED_PICTURE_COUNTS)

    c_budget = canonical_payload.get("architecture_budgets")
    a_budget = platform_adapter_payload.get("architecture_budgets")
    if isinstance(c_budget, dict) and isinstance(a_budget, dict):
        if set(c_budget.keys()) != set(a_budget.keys()):
            deltas.append(_DELTA_ARCH_BUDGET_KEYS)

    c_ext = canonical_payload.get("external_dependencies")
    a_ext = platform_adapter_payload.get("external_dependencies")
    if isinstance(c_ext, list) and isinstance(a_ext, list):
        if len(c_ext) != len(a_ext):
            deltas.append(_DELTA_EXTERNAL_DEPS_COUNT)

    c_blockers = canonical_payload.get("blockers")
    a_blockers = platform_adapter_payload.get("blockers")
    if isinstance(c_blockers, list) and isinstance(a_blockers, list):
        if len(c_blockers) != len(a_blockers):
            deltas.append(_DELTA_BLOCKERS_COUNT)

    c_this_lap = canonical_payload.get("this_lap")
    a_this_lap = platform_adapter_payload.get("this_lap")
    if isinstance(c_this_lap, list) and isinstance(a_this_lap, list):
        if len(c_this_lap) != len(a_this_lap):
            deltas.append(_DELTA_THIS_LAP_COUNT)

    c_gate = canonical_payload.get("gate_readiness")
    a_gate = platform_adapter_payload.get("gate_readiness")
    if isinstance(c_gate, list) and isinstance(a_gate, list):
        c_status = [row.get("status") for row in c_gate if isinstance(row, dict)]
        a_status = [row.get("status") for row in a_gate if isinstance(row, dict)]
        if c_status != a_status:
            deltas.append(_DELTA_GATE_STATUS_VECTOR)

    return deltas


def evaluate_parity(
    canonical_payload: dict[str, Any],
    platform_adapter_payload: dict[str, Any],
    *,
    allowed_semantic_deltas: set[str] | None = None,
) -> dict[str, list[str]]:
    mismatches = compare_canonical_and_platform_adapter(canonical_payload, platform_adapter_payload)
    deltas = semantic_deltas(canonical_payload, platform_adapter_payload)
    allowed = (
        set(_DEFAULT_ALLOWED_SEMANTIC_DELTAS)
        if allowed_semantic_deltas is None
        else set(allowed_semantic_deltas)
    )
    unexpected_deltas = [delta for delta in deltas if delta not in allowed]
    return {
        "mismatches": mismatches,
        "semantic_deltas": deltas,
        "unexpected_semantic_deltas": unexpected_deltas,
    }


def compare_export_files(
    canonical_path: Path | str = Path("outputs/whiteboard_export.json"),
    platform_adapter_path: Path | str = Path("outputs/whiteboard_export.platform_adapter.json"),
) -> list[str]:
    canonical_payload = _load_json(canonical_path)
    platform_adapter_payload = _load_json(platform_adapter_path)
    return compare_canonical_and_platform_adapter(canonical_payload, platform_adapter_payload)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare canonical whiteboard export vs platform adapter export parity."
    )
    parser.add_argument("--canonical", default="outputs/whiteboard_export.json")
    parser.add_argument("--adapter", default="outputs/whiteboard_export.platform_adapter.json")
    parser.add_argument(
        "--allow-semantic",
        action="append",
        default=[],
        help=(
            "Allow an additional semantic delta code beyond the default allowlist. "
            "Can be passed multiple times."
        ),
    )
    parser.add_argument(
        "--strict-semantic",
        action="store_true",
        help="Fail parity when any semantic delta exists, including allowlisted ones.",
    )
    args = parser.parse_args()

    canonical_payload = _load_json(args.canonical)
    adapter_payload = _load_json(args.adapter)
    allowed = set(_DEFAULT_ALLOWED_SEMANTIC_DELTAS)
    allowed.update(args.allow_semantic)
    report = evaluate_parity(
        canonical_payload,
        adapter_payload,
        allowed_semantic_deltas=allowed,
    )
    mismatches = report["mismatches"]
    if mismatches:
        print("PLATFORM EXPORT PARITY FAILED")
        for mismatch in mismatches:
            print(f"- {mismatch}")
        raise SystemExit(1)

    deltas = report["semantic_deltas"]
    unexpected = report["unexpected_semantic_deltas"]
    if args.strict_semantic and deltas:
        print("PLATFORM EXPORT PARITY FAILED (STRICT SEMANTIC)")
        for delta in deltas:
            print(f"- {delta}")
        raise SystemExit(1)
    if unexpected:
        print("PLATFORM EXPORT PARITY FAILED (UNEXPECTED SEMANTIC DELTAS)")
        for delta in unexpected:
            print(f"- {delta}")
        raise SystemExit(1)
    if deltas:
        print("PLATFORM EXPORT PARITY OK (WITH ALLOWLISTED SEMANTIC DELTAS)")
        for delta in deltas:
            print(f"- {delta}")
        return
    print("PLATFORM EXPORT PARITY OK: canonical and adapter satisfy shared v4 contract/shape checks")


if __name__ == "__main__":
    main()
