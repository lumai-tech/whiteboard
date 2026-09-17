"""analyses.fast_path — thin re-export layer for app/ views.

App views must import physics functions from here, never directly from
analyses/<discipline>/ subdirectories. This is enforced by import-linter
(see [tool.importlinter] in pyproject.toml).

fast_path may NOT import from missions/, process/, or supply/.
"""
from __future__ import annotations

from analyses.astrodynamics.orbit import (
    eclipse_fraction,
    orbital_period,
    radiation_dose_rate,
    solar_flux,
)
from analyses.astrodynamics.orbital_decay import (
    burn_duration_s,
    combined_bc,
    format_duration,
    format_lifetime,
    is_continuous_thrust,
    lifetime_estimate_years,
    orbit_decay_nrlmsise,
    post_burn_perigee_km,
    spiral_reentry_days,
    thrust_spiral_nrlmsise,
    tsiolkovsky_dv,
)
from analyses.astrodynamics.trajectory import (
    deorbit_delta_v,
    smith_ballistic_fast,
)
from analyses.astrodynamics.deorbit import deorbit_coast_arc
from analyses.astrodynamics.destructive_entry import compute_destructive_entry
from analyses.astrodynamics.reentry_ec_mc import compute_reentry_ec_mc
from analyses.astrodynamics.visibility import compute_contact_windows
from analyses.aerodynamics.cuboid_stability import compute_cuboid_stability
from analyses.aerodynamics.cg_cp_zones import (
    ZoneDef,
    VehicleCGResult,
    compute_zone_cg,
    zones_from_mission,
    static_margin_from_zones,
)
from analyses.aerodynamics.entry_cd_band import compute_entry_cd_band
from analyses.comms.comms import (
    UHF_CENTRE_FREQ_MHZ,
    link_budget,
    link_margin,
)
from analyses.comms.blackout_recovery import (
    BlackoutRecoveryResult,
    compute_blackout_recovery,
)
from analyses.propulsion.propulsion import isp_trade_curve
from analyses.cost.cost_v2 import (
    CostInputMissing,
    compute_bottomup,
    compute_reconciliation,
    compute_topdown,
    verification_burden,
)
from analyses.requirements_risk.risk import (
    _COLOUR_MAP,
    trl_gap,
)
from analyses.structures.thermal_tps import (
    A_NOSE_M2,
    DEFAULT_T_EXPOSURE_S,
    DEFAULT_T_INITIAL_K,
    HARLEM_ALPHA_M2_S,
    HARLEM_K_W_MK,
    T_MAX_ELECTRONICS_K,
    HarlemSizingResult,
    TpsBondlineResult,
    compute_harlem_sizing,
    tps_bondline_budget,
)
# P47 — thermal_margin substrate via fast_path (import-linter compliant).
# compute_thermal_margin + the two YAML loaders feed
# app.domain.system_design.compute_system_design's M1 thermal branch.
from analyses.thermal_orbital import (
    ThermalMarginResult,
    compute_thermal_margin,
    load_coupling_params,
    load_node_params,
)

__all__ = [
    # astrodynamics — orbit
    "orbital_period",
    "eclipse_fraction",
    "solar_flux",
    "radiation_dose_rate",
    # astrodynamics — orbital decay (Phase 25 + Phase 26)
    "burn_duration_s",
    "combined_bc",
    "format_duration",
    "format_lifetime",
    "is_continuous_thrust",
    "lifetime_estimate_years",
    "orbit_decay_nrlmsise",
    "post_burn_perigee_km",
    "spiral_reentry_days",
    "thrust_spiral_nrlmsise",
    "tsiolkovsky_dv",
    # astrodynamics — trajectory
    "smith_ballistic_fast",
    "deorbit_delta_v",
    # astrodynamics — deorbit
    "deorbit_coast_arc",
    # astrodynamics — destructive entry
    "compute_destructive_entry",
    "compute_reentry_ec_mc",
    # astrodynamics — visibility (Phase 26 / STEP2-09)
    "compute_contact_windows",
    # aerodynamics — stability, Cd banding, zone-weighted CG/CP (Hosted_IOD)
    "compute_cuboid_stability",
    "compute_entry_cd_band",
    "ZoneDef",
    "VehicleCGResult",
    "compute_zone_cg",
    "zones_from_mission",
    "static_margin_from_zones",
    # comms (Phase 26 / STEP2-09 + D-24)
    "UHF_CENTRE_FREQ_MHZ",
    "link_budget",
    "link_margin",
    # comms — blackout recovery (Hosted_IOD)
    "BlackoutRecoveryResult",
    "compute_blackout_recovery",
    # propulsion
    "isp_trade_curve",
    # cost
    "CostInputMissing",
    "compute_topdown",
    "compute_bottomup",
    "compute_reconciliation",
    "verification_burden",
    # requirements / risk
    "_COLOUR_MAP",
    "trl_gap",
    # structures — thermal TPS (Phase 25 / HARLEM L1)
    "A_NOSE_M2",
    "DEFAULT_T_EXPOSURE_S",
    "HARLEM_ALPHA_M2_S",
    "HARLEM_K_W_MK",
    "T_MAX_ELECTRONICS_K",
    "DEFAULT_T_INITIAL_K",
    "HarlemSizingResult",
    "TpsBondlineResult",
    "compute_harlem_sizing",
    "tps_bondline_budget",
    # thermal_orbital — 30-node TMM substrate (P44B + P47)
    "ThermalMarginResult",
    "compute_thermal_margin",
    "load_coupling_params",
    "load_node_params",
]
