"""Low-fidelity controlled-recovery targeting and containment screening.

This module intentionally separates two questions:

* does the selected orbital plane geometrically reach the recovery target; and
* does the propagated landing distribution remain inside the declared zone?

An actual UTC ignition solution additionally requires a provider state vector
(epoch, RAAN and orbital phase).  Missing state-vector fields therefore remain an
explicit targeting warning instead of being replaced by a fabricated window.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from analyses.astrodynamics.visibility import back_calculate_eip, ground_track_arc

_MU_EARTH_KM3_S2 = 398600.4418
_EARTH_RADIUS_KM = 6371.0
_METRES_PER_DEG_LAT = 111_320.0


@dataclass(frozen=True)
class RecoveryTargetingResult:
    plane_access: bool
    plane_access_margin_deg: float
    orbit_period_min: float
    nominal_opportunities_per_day: int
    nominal_opportunity_spacing_hr: float | None
    launch_state_complete: bool
    missing_launch_state_fields: tuple[str, ...]
    eip_lat_deg: float
    eip_lon_deg: float
    burn_lat_deg: float
    burn_lon_deg: float
    recovery_lat_deg: float
    recovery_lon_deg: float
    entry_downrange_km: float
    containment_probability: float | None
    retained_landing_samples: int
    containment_threshold: float
    containment_pass: bool | None
    confidence_sigma: float
    ellipse_major_radius_km: float | None
    ellipse_minor_radius_km: float | None
    zone_radius_km: float
    delta_v_margin_ms: float | None
    propulsion_margin_pass: bool | None
    targeting_closed: bool


def _maximum_groundtrack_latitude_deg(inclination_deg: float) -> float:
    inclination = abs(inclination_deg) % 180.0
    return min(inclination, 180.0 - inclination)


def _point_in_polygon(
    lat_deg: float,
    lon_deg: float,
    boundary: Sequence[tuple[float, float]],
) -> bool:
    """Ray-casting point-in-polygon test for a small non-dateline zone."""

    inside = False
    count = len(boundary)
    if count < 3:
        return False
    previous = count - 1
    for current in range(count):
        lat_i, lon_i = boundary[current]
        lat_j, lon_j = boundary[previous]
        crosses = (lat_i > lat_deg) != (lat_j > lat_deg)
        if crosses:
            lon_intersection = (lon_j - lon_i) * (lat_deg - lat_i) / ((lat_j - lat_i) or 1e-12) + lon_i
            if lon_deg < lon_intersection:
                inside = not inside
        previous = current
    return inside


def _inside_recovery_zone(
    *,
    lat_deg: float,
    lon_deg: float,
    centre_lat_deg: float,
    centre_lon_deg: float,
    radius_km: float,
    boundary: Sequence[tuple[float, float]],
) -> bool:
    if len(boundary) >= 3:
        return _point_in_polygon(lat_deg, lon_deg, boundary)
    north_km = (lat_deg - centre_lat_deg) * _METRES_PER_DEG_LAT / 1000.0
    east_scale = _METRES_PER_DEG_LAT * max(math.cos(math.radians(centre_lat_deg)), 1e-6)
    east_km = (lon_deg - centre_lon_deg) * east_scale / 1000.0
    return math.hypot(north_km, east_km) <= radius_km


def compute_recovery_targeting(
    *,
    orbit_alt_km: float,
    inclination_deg: float,
    recovery_lat_deg: float,
    recovery_lon_deg: float,
    recovery_radius_km: float,
    recovery_boundary: Sequence[tuple[float, float]] = (),
    entry_downrange_km: float,
    coast_duration_min: float,
    north_offsets_m: Sequence[float] = (),
    east_offsets_m: Sequence[float] = (),
    ellipse_major_sigma_m: float | None = None,
    ellipse_minor_sigma_m: float | None = None,
    confidence_sigma: float = 2.0,
    containment_threshold: float = 0.95,
    delta_v_margin_ms: float | None = None,
    launch_raan_deg: float | None = None,
    launch_epoch_utc: str | None = None,
    launch_argument_of_latitude_deg: float | None = None,
    recovery_zone_authority_confirmed: bool = False,
    guidance_dispersion_qualified: bool = False,
) -> RecoveryTargetingResult:
    """Screen selected-orbit access, EIP geometry and zone containment.

    The EIP is back-projected from the recovery aim point using the atmospheric
    downrange supplied by the entry-corridor model.  The burn point is then
    propagated backwards over the de-orbit coast on the selected circular orbit.
    """

    if orbit_alt_km <= 0.0:
        raise ValueError("orbit_alt_km must be positive")
    if recovery_radius_km <= 0.0:
        raise ValueError("recovery_radius_km must be positive")
    if entry_downrange_km <= 0.0:
        raise ValueError("entry_downrange_km must be positive")
    if not 0.0 < containment_threshold <= 1.0:
        raise ValueError("containment_threshold must be in (0, 1]")

    maximum_latitude_deg = _maximum_groundtrack_latitude_deg(inclination_deg)
    plane_access_margin_deg = maximum_latitude_deg - abs(recovery_lat_deg)
    plane_access = plane_access_margin_deg >= 0.0
    orbit_radius_km = _EARTH_RADIUS_KM + orbit_alt_km
    orbit_period_s = 2.0 * math.pi * math.sqrt(orbit_radius_km**3 / _MU_EARTH_KM3_S2)
    opportunities_per_day = 2 if plane_access else 0
    opportunity_spacing_hr = 24.0 / opportunities_per_day if opportunities_per_day else None

    launch_state = {
        "RAAN": launch_raan_deg,
        "epoch": launch_epoch_utc,
        "argument_of_latitude": launch_argument_of_latitude_deg,
    }
    missing_launch_state_fields = tuple(name for name, value in launch_state.items() if value is None)

    eip_lat_deg, eip_lon_deg = back_calculate_eip(
        recovery_lat_deg=recovery_lat_deg,
        recovery_lon_deg=recovery_lon_deg,
        incl_deg=inclination_deg,
        entry_downrange_km=entry_downrange_km,
    )
    burn_arc = ground_track_arc(
        eip_lat_deg=eip_lat_deg,
        eip_lon_deg=eip_lon_deg,
        incl_deg=inclination_deg,
        orbit_alt_km=orbit_alt_km,
        t_start_s=-max(coast_duration_min, 0.0) * 60.0,
        t_end_s=0.0,
        n_points=2,
    )
    burn_point = burn_arc[0]

    paired_count = min(len(north_offsets_m), len(east_offsets_m))
    contained = 0
    for north_m, east_m in zip(north_offsets_m[:paired_count], east_offsets_m[:paired_count], strict=False):
        lat_deg = recovery_lat_deg + float(north_m) / _METRES_PER_DEG_LAT
        lon_scale = _METRES_PER_DEG_LAT * max(math.cos(math.radians(recovery_lat_deg)), 1e-6)
        lon_deg = recovery_lon_deg + float(east_m) / lon_scale
        if _inside_recovery_zone(
            lat_deg=lat_deg,
            lon_deg=lon_deg,
            centre_lat_deg=recovery_lat_deg,
            centre_lon_deg=recovery_lon_deg,
            radius_km=recovery_radius_km,
            boundary=recovery_boundary,
        ):
            contained += 1

    containment_probability = contained / paired_count if paired_count > 0 else None
    containment_pass = containment_probability >= containment_threshold if containment_probability is not None else None
    propulsion_margin_pass = delta_v_margin_ms >= 0.0 if delta_v_margin_ms is not None else None
    major_radius_km = confidence_sigma * ellipse_major_sigma_m / 1000.0 if ellipse_major_sigma_m is not None else None
    minor_radius_km = confidence_sigma * ellipse_minor_sigma_m / 1000.0 if ellipse_minor_sigma_m is not None else None

    targeting_closed = bool(
        plane_access
        and not missing_launch_state_fields
        and recovery_zone_authority_confirmed
        and guidance_dispersion_qualified
        and containment_pass is True
        and propulsion_margin_pass is True
    )
    return RecoveryTargetingResult(
        plane_access=plane_access,
        plane_access_margin_deg=plane_access_margin_deg,
        orbit_period_min=orbit_period_s / 60.0,
        nominal_opportunities_per_day=opportunities_per_day,
        nominal_opportunity_spacing_hr=opportunity_spacing_hr,
        launch_state_complete=not missing_launch_state_fields,
        missing_launch_state_fields=missing_launch_state_fields,
        eip_lat_deg=eip_lat_deg,
        eip_lon_deg=eip_lon_deg,
        burn_lat_deg=float(burn_point["lat_deg"]),
        burn_lon_deg=float(burn_point["lon_deg"]),
        recovery_lat_deg=recovery_lat_deg,
        recovery_lon_deg=recovery_lon_deg,
        entry_downrange_km=entry_downrange_km,
        containment_probability=containment_probability,
        retained_landing_samples=paired_count,
        containment_threshold=containment_threshold,
        containment_pass=containment_pass,
        confidence_sigma=confidence_sigma,
        ellipse_major_radius_km=major_radius_km,
        ellipse_minor_radius_km=minor_radius_km,
        zone_radius_km=recovery_radius_km,
        delta_v_margin_ms=delta_v_margin_ms,
        propulsion_margin_pass=propulsion_margin_pass,
        targeting_closed=targeting_closed,
    )


__all__ = ["RecoveryTargetingResult", "compute_recovery_targeting"]
