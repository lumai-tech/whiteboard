from __future__ import annotations

from dataclasses import dataclass

THERMAL_FIDELITY_ASSERTED_PROFILE = "asserted_profile"
THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX = "analytic_orbital_flux"

_THERMAL_FIDELITY_SELECTABLE = (
    THERMAL_FIDELITY_ASSERTED_PROFILE,
    THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
)

_THERMAL_FIDELITY_ALIAS_MAP = {
    "asserted_profile": THERMAL_FIDELITY_ASSERTED_PROFILE,
    "asserted": THERMAL_FIDELITY_ASSERTED_PROFILE,
    "rung0": THERMAL_FIDELITY_ASSERTED_PROFILE,
    "rung_0": THERMAL_FIDELITY_ASSERTED_PROFILE,
    "analytic_orbital_flux": THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
    "analytic": THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
    "rung1": THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
    "rung_1": THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
}


@dataclass(frozen=True)
class ThermalFidelitySelection:
    requested_method: str
    effective_method: str
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class ThermalFidelityMetadata:
    method_id: str
    fidelity_rung: str
    physics_claims: tuple[str, ...]
    limitations: tuple[str, ...]
    required_inputs: tuple[str, ...]


def selectable_thermal_fidelities() -> tuple[str, ...]:
    return _THERMAL_FIDELITY_SELECTABLE


def resolve_thermal_fidelity(method: str | None) -> ThermalFidelitySelection:
    raw = str(method).strip().lower() if method is not None else ""
    if not raw:
        return ThermalFidelitySelection(
            requested_method=THERMAL_FIDELITY_ASSERTED_PROFILE,
            effective_method=THERMAL_FIDELITY_ASSERTED_PROFILE,
            warnings=(),
        )
    mapped = _THERMAL_FIDELITY_ALIAS_MAP.get(raw)
    if mapped is None:
        return ThermalFidelitySelection(
            requested_method=raw,
            effective_method=THERMAL_FIDELITY_ASSERTED_PROFILE,
            warnings=(
                f"Unsupported thermal fidelity '{raw}'. Falling back to "
                f"'{THERMAL_FIDELITY_ASSERTED_PROFILE}'.",
            ),
        )
    warnings: list[str] = []
    if raw in {"asserted", "rung0", "rung_0"}:
        warnings.append(
            f"'{raw}' is deprecated; use '{THERMAL_FIDELITY_ASSERTED_PROFILE}'.",
        )
    if raw in {"analytic", "rung1", "rung_1"}:
        warnings.append(
            f"'{raw}' is deprecated; use '{THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX}'.",
        )
    return ThermalFidelitySelection(
        requested_method=raw,
        effective_method=mapped,
        warnings=tuple(warnings),
    )


def normalize_thermal_fidelity(method: str | None) -> str:
    return resolve_thermal_fidelity(method).effective_method


def thermal_fidelity_metadata(method: str | None) -> ThermalFidelityMetadata:
    resolved = normalize_thermal_fidelity(method)
    if resolved == THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX:
        return ThermalFidelityMetadata(
            method_id=THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
            fidelity_rung="rung 1",
            physics_claims=(
                "Host boundary uses provider-kind dispatch (host_regulated, free_surface_flux, provider_supplied, aeroheating).",
                "Hosted cases use declared host-interface ranges when sourced (fallback is explicitly flagged open).",
                "Free-flyer cases derive sunlit/eclipse equilibrium with sourced optics and radiator rejection (A_emit > A_absorb).",
                "Sun-pointing is modeled as a first-class case driver through effective absorbed solar.",
            ),
            limitations=(
                "Orbit-average analytic balance; not a time-marched external flux solve.",
                "Single external host boundary node with grey-body optics and first-pass radiator assumptions.",
                "Free-flyer hot/cold values remain sensitive to declared radiator area and attitude selection.",
                "provider_supplied and aeroheating are registered stubs in this tranche.",
            ),
            required_inputs=(
                "mission.shared.orbit_alt_km",
                "mission.shared.inclination_deg",
                "thermal case attitude (nadir or sun_pointing)",
                "architecture + phase to resolve boundary provider kind",
                "host ICD interface range (for host_regulated) or asserted fallback",
                "payload optical parameters (absorptivity, emissivity, external area, albedo, Earth-IR flux)",
            ),
        )
    return ThermalFidelityMetadata(
        method_id=THERMAL_FIDELITY_ASSERTED_PROFILE,
        fidelity_rung="rung 0",
        physics_claims=(
            "Two-sided margin over bounded host profiles across nine canonical thermal cases.",
        ),
        limitations=(
            "Host boundary is asserted first-pass scoping data, not flux or attitude derived.",
            "Sun-pointing effects are not directly solved in this rung.",
        ),
        required_inputs=(
            "standard_case_catalogue host profile (mean_K, amplitude_K, period_s)",
        ),
    )
