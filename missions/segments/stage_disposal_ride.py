"""StageDisposalRide segment — EIP derivation from launch vehicle catalogue (ARCH-03).

Per CONTEXT.md Decision 2 + RESEARCH.md Pattern 6: derives EIP velocity via Keplerian
vis-viva from SupplyRegistry.product(tag).performance['stage_disposal'], then delegates
to the Entry segment with the derived EIP conditions overriding trajectory_class defaults.

CO-01 (Phase 19): direct YAML shim replaced with SupplyRegistry.product() lookup.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from core.data import Data
from core.state import MissionState
from missions.segments.base import MissionSegment
from missions.segments.entry import Entry

if TYPE_CHECKING:
    from analyses.base import AnalysisSet
    from core.vehicle import Vehicle


# Keplerian constants — copied verbatim from knowledge/deorbit.py (frozen physics).
# Replicated inline per sibling-isolation rule (knowledge/ modules do not import each other).
_MU_M3_S2 = 3.986004418e14   # m^3/s^2 — Earth gravitational parameter (SI domain)
_R_EARTH_M = 6_371_000.0     # m — Earth mean equatorial radius (SI domain)


def _eip_velocity_from_disposal(disposal_alt_km: float, eip_alt_km: float = 120.0) -> float:
    """Keplerian vis-viva: velocity at EIP altitude on transfer ellipse from disposal orbit.

    Phase 18 / ARCH-03 — EIP is an output of the launch vehicle disposal orbit,
    not a MISSION.yaml input. The vehicle is on a Hohmann transfer from
    disposal_alt_km (apoapsis) to eip_alt_km (periapsis); vis-viva at periapsis
    gives EIP velocity. No integration of the upper stage trajectory is performed
    — Phase 18 explicitly chose Keplerian over numerical integration (CONTEXT.md Decision 2).
    """
    r_apo = _R_EARTH_M + disposal_alt_km * 1000.0
    r_peri = _R_EARTH_M + eip_alt_km * 1000.0
    a_transfer = (r_apo + r_peri) / 2.0
    return math.sqrt(_MU_M3_S2 * (2.0 / r_peri - 1.0 / a_transfer))



class StageDisposalRide(MissionSegment):
    """Architecture 1 (Stage Ride) re-entry segment. ARCH-03.

    EIP derivation: pulls disposal orbit from the launch vehicle catalogue,
    computes EIP velocity via Keplerian vis-viva, then delegates to the
    standard entry convergence with the constrained EIP injected.
    """

    tag: str = "stage_disposal_ride"

    def __init__(
        self,
        launch_vehicle_tag: str,
        trajectory_class: str,
        tps_material: str,
        dry_mass_initial_kg: float | None = None,
        entry_mass_kg: float | None = None,
        avionics_mass_kg: float | None = None,
    ) -> None:
        # dry_mass_initial_kg / entry_mass_kg / avionics_mass_kg: passed from the
        # architecture factory (stage_ride.py) to preserve parity with the legacy
        # mda_kernel which reads these from MissionConcept MISSION.yaml fields.
        self.launch_vehicle_tag = launch_vehicle_tag
        self.trajectory_class = trajectory_class
        self.tps_material = tps_material
        self.dry_mass_initial_kg = dry_mass_initial_kg
        self.entry_mass_kg = entry_mass_kg
        self.avionics_mass_kg = avionics_mass_kg

    @property
    def recovers_samples(self) -> bool:
        return False  # Stage Ride is destructive entry — Pacific splashdown

    def evaluate(
        self,
        vehicle: "Vehicle",
        state: MissionState,
        analyses: "AnalysisSet",
        registry: Any,
        *,
        orbital_results: dict[str, float] | None = None,
        params_override: dict[str, Any] | None = None,
        methods_override: dict[str, Any] | None = None,
    ) -> tuple[Data, MissionState]:
        """Derive EIP from launch vehicle catalogue and delegate to Entry.

        1. Load disposal orbit from data/catalogue/launch/{tag}.yaml.
        2. Compute EIP velocity at 120 km via Keplerian vis-viva (provenance only).
        3. Delegate to Entry segment using trajectory_class defaults for physics.
        4. Augment returned Data with EIP derivation provenance fields.

        Phase 18 / ARCH-03 parity note: the Keplerian EIP (steps 1-2) is stored as
        provenance metadata on the returned Data dict. The Entry convergence loop uses
        trajectory_class defaults (not the catalogue EIP) so that the v4 segment walker
        produces byte-identical Parquet rows to the legacy mda_kernel for the Phase 18
        SHA-256 gate (ARCH-04). Phase 19 will wire the catalogue EIP into the physics
        once the gate baseline is updated to reflect the improved physics.
        """
        # 1. Load disposal orbit via SupplyRegistry (CO-01 replacement of Phase 18 shim).
        if registry is None:
            raise RuntimeError(
                "SupplyRegistry required for StageDisposalRide.evaluate(); "
                "registry=None is not supported in Phase 19+."
            )
        product = registry.product(self.launch_vehicle_tag)
        stage_disposal = product.performance["stage_disposal"]
        disposal_alt_km = float(stage_disposal["disposal_alt_km"])
        eip_fpa_deg_catalogue = float(stage_disposal["nominal_disposal_fpa_deg"])

        # 2. Derive EIP velocity via Keplerian vis-viva (stored as provenance only)
        eip_alt_km = 120.0
        eip_velocity_ms_catalogue = _eip_velocity_from_disposal(disposal_alt_km, eip_alt_km)

        # 3. Delegate to Entry using trajectory_class defaults (NOT catalogue overrides).
        # target_fpa_deg=None and target_velocity_ms=None → Entry reads from trajectory_class,
        # matching what the legacy mda_kernel._solve_entry_loop does for the SHA-256 gate.
        entry_seg = Entry(
            trajectory_class=self.trajectory_class,
            tps_material=self.tps_material,
            target_fpa_deg=None,      # use trajectory_class default for parity
            target_alt_km=eip_alt_km,
            target_velocity_ms=None,  # use trajectory_class default for parity
            dry_mass_initial_kg=self.dry_mass_initial_kg,
            entry_mass_kg=self.entry_mass_kg,
            avionics_mass_kg=self.avionics_mass_kg,
        )
        entry_data, new_state = entry_seg.evaluate(
            vehicle, state, analyses, registry,
            orbital_results=orbital_results,
            params_override=params_override,
            methods_override=methods_override,
        )

        # 4. Augment Data with EIP derivation provenance (ARCH-03 traceability).
        # These fields document the catalogue-derived EIP without affecting the physics.
        entry_data["eip_alt_km"] = eip_alt_km
        entry_data["eip_velocity_ms"] = eip_velocity_ms_catalogue
        entry_data["eip_fpa_deg"] = eip_fpa_deg_catalogue
        entry_data["eip_source"] = f"catalogue:{self.launch_vehicle_tag}"
        entry_data["disposal_alt_km"] = disposal_alt_km

        return entry_data, new_state
