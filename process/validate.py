from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from schema.mission_model import MissionModel, SubsystemConfig

# ---------------------------------------------------------------------------
# Semantic check functions — each raises ValueError on failure
# ---------------------------------------------------------------------------

def _check_trade_weights_sum_to_one(mission: MissionModel) -> None:
    """Trade study MOE weights must sum to 1.0 ± 0.01."""
    if mission.trade_study is None or mission.trade_study.moes is None:
        return
    total = sum(m.weight for m in mission.trade_study.moes)
    if abs(total - 1.0) > 0.01:
        raise ValueError(
            f"trade_study.moes weights sum to {total:.4f}; must sum to 1.0 (±0.01)"
        )


def _check_open_decisions_have_fallback(mission: MissionModel) -> None:
    """Every open decision must have a non-empty fallback."""
    if mission.decisions is None:
        return
    for dec in mission.decisions:
        if dec.status.value == "open" and not dec.fallback:
            raise ValueError(
                f"decisions[{dec.id}].fallback is missing; required for open decisions"
            )


def _check_missing_owner_resolved(mission: MissionModel) -> None:
    """Decision owners must not be the placeholder string 'unknown'."""
    if mission.decisions is None:
        return
    for dec in mission.decisions:
        if dec.owner.strip().lower() == "unknown":
            raise ValueError(
                f"decisions[{dec.id}].owner is 'unknown'; assign a real owner before gate"
            )


def _check_methods_exist(mission: MissionModel) -> None:
    """Each method name in methods: block must exist in the corresponding AVAILABLE_METHODS."""
    from analyses.structures import mass as mass_mod
    from analyses.structures import thermal as therm_mod
    from analyses.astrodynamics import trajectory as traj_mod

    checks: list[tuple[str, str, dict[str, Any]]] = [
        ("methods.trajectory.entry_integrator",
         mission.methods.trajectory.entry_integrator, traj_mod.AVAILABLE_METHODS),
        ("methods.thermal.heating_relation",
         mission.methods.thermal.heating_relation, therm_mod.AVAILABLE_METHODS),
        ("methods.thermal.tps_sizing_method",
         mission.methods.thermal.tps_sizing_method, therm_mod.AVAILABLE_METHODS),
        ("methods.mass.structural_method",
         mission.methods.mass.structural_method, mass_mod.AVAILABLE_METHODS),
        ("methods.mass.recovery_method",
         mission.methods.mass.recovery_method, mass_mod.AVAILABLE_METHODS),
        ("methods.mass.closure_method",
         mission.methods.mass.closure_method, mass_mod.AVAILABLE_METHODS),
    ]
    for field_path, method_name, available in checks:
        if method_name not in available:
            raise ValueError(
                f"{field_path}: '{method_name}' not found in AVAILABLE_METHODS "
                f"(available: {sorted(available.keys())})"
            )


def _check_tps_candidates_known(mission: MissionModel) -> None:
    """TPS material in each scenario must be in data/tps_candidates.yaml."""
    tps_path = Path("data/tps_candidates.yaml")
    if not tps_path.exists():
        return
    with open(tps_path) as f:
        tps_data = yaml.safe_load(f)
    known_names: set[str] = {c["name"] for c in tps_data.get("tps_candidates", [])}
    for scen in mission.missions:
        if scen.tps_material not in known_names:
            raise ValueError(
                f"missions[{scen.name}].tps_material '{scen.tps_material}' "
                f"not in data/tps_candidates.yaml (known: {sorted(known_names)})"
            )


def _check_trajectory_class_known(mission: MissionModel) -> None:
    """Trajectory class in each mission must be in data/trajectory_classes.yaml."""
    tc_path = Path("data/trajectory_classes.yaml")
    if not tc_path.exists():
        return
    with open(tc_path) as f:
        tc_data = yaml.safe_load(f)
    known_names: set[str] = {c["name"] for c in tc_data.get("trajectory_classes", [])}
    for scen in mission.missions:
        if scen.trajectory_class not in known_names:
            raise ValueError(
                f"missions[{scen.name}].trajectory_class '{scen.trajectory_class}' "
                f"not in data/trajectory_classes.yaml (known: {sorted(known_names)})"
            )


_VALID_POWER_ARCHS = frozenset({"primary_battery", "solar_battery", "host_provided"})

# Phase 18 / ARCH-05: legacy concept names → architecture inference.
# Used by _inject_legacy_architecture() for v3 MISSION.yaml entries that omit
# the explicit architecture: field. New architectures (Hosted_IOD, FF_*) MUST
# declare architecture: explicitly — no inference.
_NAME_TO_ARCHITECTURE: dict[str, str] = {
    "stage_ride": "stage_ride",
    "free_flyer": "free_flyer_tug",  # closest v4 equivalent
}


def _check_missions_v2(model: MissionModel) -> None:
    """MDA-05: validate v2 MISSION.yaml structure required by the dual-loop MDA kernel.

    Raises ValueError if:
    - missions list is empty
    - any MissionConcept has no subsystems block
    - any subsystems block has an unknown power_architecture
    Warns if l2_trades is absent (optional but recommended for Phase 8 dashboard).
    """
    import warnings

    if not model.missions:
        raise ValueError("missions list is empty; at least one MissionConcept is required.")

    for mission in model.missions:
        if mission.subsystems is None:
            raise ValueError(
                f"Mission '{mission.name}' has no subsystems block. "
                "A subsystems block (adcs_type, comms_link_type, power_architecture) "
                "is required for the dual-loop MDA kernel."
            )
        arch = mission.subsystems.power_architecture
        if arch not in _VALID_POWER_ARCHS:
            raise ValueError(
                f"Mission '{mission.name}' has unknown power_architecture '{arch}'. "
                f"Expected one of: {sorted(_VALID_POWER_ARCHS)}."
            )
        if mission.l2_trades is None:
            warnings.warn(
                f"Mission '{mission.name}' has no l2_trades block. "
                "Phase 8 dashboard Step 2 will show empty L2 Trade Axes.",
                UserWarning,
                stacklevel=3,
            )


def _check_subsystems(mission: MissionModel) -> None:
    """adcs_type and comms_link_type must match entries in their catalogues."""
    adcs_path = Path("data/adcs_components.yaml")
    comms_path = Path("data/comms_components.yaml")
    if not adcs_path.exists() or not comms_path.exists():
        return
    with open(adcs_path) as f:
        adcs_data = yaml.safe_load(f)
    with open(comms_path) as f:
        comms_data = yaml.safe_load(f)
    valid_adcs: set[str] = {e["mode"] for e in adcs_data.get("adcs_components", [])}
    valid_comms: set[str] = {e["link_type"] for e in comms_data.get("comms_components", [])}
    for mc in mission.missions:
        if mc.subsystems is None:
            continue
        if mc.subsystems.adcs_type not in valid_adcs:
            raise ValueError(
                f"missions[{mc.name}].subsystems.adcs_type '{mc.subsystems.adcs_type}' "
                f"not in data/adcs_components.yaml (valid: {sorted(valid_adcs)})"
            )
        if mc.subsystems.comms_link_type not in valid_comms:
            raise ValueError(
                f"missions[{mc.name}].subsystems.comms_link_type '{mc.subsystems.comms_link_type}' "
                f"not in data/comms_components.yaml (valid: {sorted(valid_comms)})"
            )


def _maybe_warn_legacy(raw_yaml: dict[str, Any]) -> None:
    """Emit DeprecationWarning if YAML uses the deprecated scenarios: key."""
    if "scenarios" in raw_yaml and "missions" not in raw_yaml:
        import warnings
        warnings.warn(
            "MISSION.yaml uses deprecated 'scenarios:' key. "
            "Rename to 'missions:' — see Phase 6 changelog.",
            DeprecationWarning,
            stacklevel=3,
        )


def _inject_legacy_subsystems(mission: MissionModel) -> None:
    """Inject default subsystems block for legacy missions that lack one.

    Name-based heuristic: Stage-Ride (name contains 'stage'/'ride') → spin/uhf/battery;
    all others → 3axis/sband/solar. Explicit in comments so future readers understand why.
    """
    for mc in mission.missions:
        if mc.subsystems is not None:
            continue
        name_lower = mc.name.lower()
        if "stage" in name_lower or "ride" in name_lower or "demo" in name_lower:
            mc.subsystems = SubsystemConfig(
                adcs_type="spin",
                comms_link_type="uhf",
                power_architecture="primary_battery",
            )
        else:
            mc.subsystems = SubsystemConfig(
                adcs_type="3axis",
                comms_link_type="sband",
                power_architecture="solar_battery",
            )


def _inject_legacy_architecture(mission: MissionModel) -> None:
    """Inject a compatibility architecture key for concepts that omit it.

    Phase 18 / ARCH-05 — backward compatibility for v3 MISSION.yaml.
    Called after model_validate(), before semantic checks. Mirrors the
    _inject_legacy_subsystems pattern.

    Legacy name mapping (case-insensitive):
        - 'stage_ride' → ``stage_ride``
        - 'free_flyer' → ``free_flyer_tug``
    Concepts whose name does not match a legacy key MUST declare
    architecture: explicitly — otherwise this function raises ValueError
    (caught by validate_mission → sys.exit(1)).
    """
    import warnings

    for mc in mission.missions:
        if mc.architecture is not None:
            continue
        name_lower = mc.name.lower()
        arch = _NAME_TO_ARCHITECTURE.get(name_lower)
        if arch is None:
            raise ValueError(
                f"Mission '{mc.name}' has no architecture: field and name "
                f"does not match a known legacy architecture "
                f"(known: {sorted(_NAME_TO_ARCHITECTURE.keys())}). "
                f"Add 'architecture:' to MISSION.yaml using one of the "
                f"declared architecture string values "
                f"(hosted_cubelab_iod, stage_ride, free_flyer_tug, "
                f"free_flyer_bus, free_flyer_inhouse)."
            )
        mc.architecture = arch
        warnings.warn(
            f"Mission '{mc.name}': architecture: field absent; inferred as "
                f"{arch!r}. Add explicit architecture: field to "
            f"MISSION.yaml to silence this warning.",
            DeprecationWarning,
            stacklevel=3,
        )


def _check_interface_refs_format(mission: MissionModel) -> None:
    """CTQ ids must follow CTQ-NNN format."""
    if mission.ctqs is None:
        return
    import re
    pattern = re.compile(r"^CTQ-\d+$")
    for ctq in mission.ctqs:
        if not pattern.match(ctq.id):
            raise ValueError(
                f"ctqs[{ctq.id}].id must follow CTQ-NNN format"
            )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

_SEMANTIC_CHECKS = [
    _check_trade_weights_sum_to_one,
    _check_open_decisions_have_fallback,
    _check_missing_owner_resolved,
    _check_methods_exist,
    _check_tps_candidates_known,
    _check_trajectory_class_known,
    _check_interface_refs_format,
    _check_subsystems,
    _check_missions_v2,  # MDA-05: v2 structure validation
]


def load_validated_mission(path: str) -> MissionModel:
    """Canonical mission-validation entrypoint.

    Performs structural validation, legacy compatibility injections, and semantic
    checks, then returns the validated MissionModel.

    Raises:
        FileNotFoundError: path does not exist.
        ValidationError: structural schema validation fails.
        ValueError: semantic checks or legacy architecture injection fail.
    """
    mission_path = Path(path)
    if not mission_path.exists():
        raise FileNotFoundError(f"MISSION.yaml not found at {path}")

    with open(mission_path) as f:
        raw: dict[str, Any] = yaml.safe_load(f)

    # Warn if file uses deprecated scenarios: key
    _maybe_warn_legacy(raw)

    # Structural validation
    mission = MissionModel.model_validate(raw)

    # Inject default subsystems for legacy missions that lack the block
    _inject_legacy_subsystems(mission)

    # Compatibility for pre-scenario mission records that omit architecture.
    _inject_legacy_architecture(mission)

    # Semantic checks
    for check_fn in _SEMANTIC_CHECKS:
        check_fn(mission)

    return mission


def validate_mission(path: str) -> MissionModel:
    """CLI-compatible mission validator.

    Delegates to the canonical loader and preserves the historical SystemExit
    behavior used by existing process and test call sites.
    """
    try:
        return load_validated_mission(path)
    except FileNotFoundError:
        print(f"ERROR: MISSION.yaml not found at {path}", file=sys.stderr)
        sys.exit(1)
    except ValidationError as exc:
        print(f"ERROR: MISSION.yaml structural validation failed:\n{exc}", file=sys.stderr)
        sys.exit(1)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Validate MISSION.yaml")
    parser.add_argument("path", nargs="?", default="MISSION.yaml", help="Path to MISSION.yaml")
    args = parser.parse_args()

    validate_mission(args.path)
    print(f"OK: {args.path} is valid")
