"""Jacobian computation — central finite difference sensitivities (Phase 20 / EXPORT-05)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    pass

PERTURBATION_STEPS: dict[str, float] = {
    "orbit_alt_km": 5.0,
    "science_duration_days": 5.0,
    "payload_mass_kg": 0.5,
}

_ELIGIBLE_AXES: dict[str, set[str]] = {
    "stage_ride":          {"payload_mass_kg"},
    "hosted_cubelab_iod":  {"science_duration_days", "payload_mass_kg"},
    "free_flyer_tug":      {"orbit_alt_km", "science_duration_days", "payload_mass_kg"},
    "free_flyer_bus":      {"orbit_alt_km", "science_duration_days", "payload_mass_kg"},
    "free_flyer_inhouse":  {"orbit_alt_km", "science_duration_days", "payload_mass_kg"},
}

_SCHEMA_VERSION = "1.0"


@dataclass(frozen=True)
class AxisSensitivity:
    axis: str
    step: float
    d_total_mass_kg: float
    d_tps_mass_kg: float | None


@dataclass(frozen=True)
class ArchitectureJacobian:
    architecture_tag: str
    axes: tuple[AxisSensitivity, ...]


def _central_diff(f_plus: float, f_minus: float, step: float) -> float:
    return (f_plus - f_minus) / (2.0 * step)


def _jacobian_hash_content(cache: dict[str, Any]) -> dict[str, Any]:
    """Whitelist hash content — exclude generated_at for determinism."""
    return {
        "schema_version": cache["schema_version"],
        "perturbation_steps": cache["perturbation_steps"],
        "architectures": cache["architectures"],
    }


def _get_mass_outputs(mr: Any) -> tuple[float, float | None]:
    seg = mr.segments.get("entry") or mr.segments.get("stage_disposal_ride")
    if seg is None:
        return float("nan"), None
    total = float(seg.get("total_mass_kg", float("nan")))
    tps = seg.get("tps_mass_kg")
    return total, float(tps) if tps is not None else None


def _perturb_vehicle(vehicle: Any, axis: str, delta: float) -> Any:
    """Return a NEW vehicle with one axis perturbed by delta."""
    import copy  # noqa: PLC0415
    v = copy.deepcopy(vehicle)
    if axis == "payload_mass_kg":
        v.payload.mass_kg += delta
    return v


def _perturb_mission(mission: Any, axis: str, delta: float) -> Any:
    """Return a NEW mission with one axis perturbed by delta."""
    import copy  # noqa: PLC0415
    m = copy.deepcopy(mission)
    if axis == "orbit_alt_km":
        m.design_point.orbit_alt_km += delta
    elif axis == "science_duration_days":
        for seg in m.segments:
            if hasattr(seg, "duration_days"):
                seg.duration_days += delta
                break
    return m


def _make_mda(analyses: Any) -> Any:
    from process.mda import MDA  # noqa: PLC0415
    return MDA(analyses)


_MDA_CLASS: Any = None  # overridable in tests via monkeypatch


def _get_mda(analyses: Any) -> Any:
    if _MDA_CLASS is not None:
        return _MDA_CLASS(analyses)
    return _make_mda(analyses)


def compute_jacobian(
    scenarios_to_run: list[Any],
    build_vehicle_fn: Callable,
    build_mission_fn: Callable,
    analyses: Any,
    registry: Any,
) -> dict[str, Any]:
    """Compute central finite difference Jacobian for all eligible architectures.

    Perturbs vehicle/mission objects directly (not params_override) so the MDA
    segment walker runs normally for each ±step evaluation.
    generated_at is excluded from SHA-256 hash via _jacobian_hash_content().
    """
    arch_results: dict[str, Any] = {}

    for scenario in scenarios_to_run:
        architecture = getattr(scenario, "architecture", "")
        arch_tag = str(getattr(architecture, "value", architecture) or "")
        if not arch_tag:
            continue

        eligible = _ELIGIBLE_AXES.get(arch_tag, set())
        if not eligible:
            continue

        mda = _get_mda(analyses)
        axis_data: dict[str, dict[str, float]] = {}

        for axis in sorted(eligible):
            step = PERTURBATION_STEPS[axis]
            try:
                v_base = build_vehicle_fn(scenario)
                m_base = build_mission_fn(scenario)

                v_plus = _perturb_vehicle(v_base, axis, +step)
                m_plus = _perturb_mission(m_base, axis, +step)
                mr_plus = mda.run(v_plus, m_plus, registry=registry)

                v_minus = _perturb_vehicle(v_base, axis, -step)
                m_minus = _perturb_mission(m_base, axis, -step)
                mr_minus = mda.run(v_minus, m_minus, registry=registry)

                total_plus, tps_plus = _get_mass_outputs(mr_plus)
                total_minus, tps_minus = _get_mass_outputs(mr_minus)
                d_total = round(_central_diff(total_plus, total_minus, step), 6)
                entry: dict[str, float] = {"total_mass_kg": d_total}
                if tps_plus is not None and tps_minus is not None:
                    entry["tps_mass_kg"] = round(_central_diff(tps_plus, tps_minus, step), 6)
                axis_data[axis] = entry
            except Exception:  # noqa: BLE001
                continue

        if axis_data:
            arch_results[arch_tag] = axis_data

    return {
        "schema_version": _SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "perturbation_steps": {k: PERTURBATION_STEPS[k] for k in sorted(PERTURBATION_STEPS)},
        "architectures": arch_results,
    }
