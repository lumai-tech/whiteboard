from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class TrajectoryTimeSeries:
    """Time-series arrays from integrate_3dof (TRAJ-04 / Phase 12).

    All arrays must be the same length and aligned to the same time grid.
    """
    time_s: tuple[float, ...]
    alt_km: tuple[float, ...]
    vel_ms: tuple[float, ...]
    fpa_deg: tuple[float, ...]
    heating_rate_W_m2: tuple[float, ...]  # noqa: N815  # W/m^2 = Watts per square metre


@dataclass(frozen=True)
class TrajectoryResult:
    """Output of knowledge/trajectory.py smith_ballistic."""
    peak_decel_g: float
    peak_heating_alt_km: float
    peak_heating_vel_ms: float          # m/s — NOT km/s; Sutton-Graves input
    rho_stag_peak_kg_m3: float
    heat_load_proxy_J: float  # noqa: N815  # J = Joules energy unit; B36 proxy formula
    shear_proxy_Pa: float  # noqa: N815  # Pa = Pascals pressure unit
    feasible: bool
    constraint_violated: str | None
    # NEW (TRAJ-04 / Phase 12) — must be LAST to preserve positional construction in 438 existing tests.
    time_series: TrajectoryTimeSeries | None = None


@dataclass(frozen=True)
class TPSResult:
    """Output of knowledge/thermal.py hybrid_hbi_recession."""
    tps_thickness_m: float
    tps_areal_density_kg_m2: float
    forebody_tps_mass_kg: float
    backshell_tps_mass_kg: float
    total_tps_mass_kg: float
    recession_depth_m: float
    hbi_thickness_m: float
    feasible: bool
    constraint_violated: str | None


@dataclass(frozen=True)
class RecoveryResult:
    """Output of knowledge/mass.py recovery_parachute."""
    chute_area_m2: float
    recovery_mass_kg: float


@dataclass(frozen=True)
class MassResult:
    """Output of knowledge/mass.py closed_loop."""
    struct_mass_kg: float
    total_tps_mass_kg: float
    recovery_mass_kg: float
    closed_dry_mass_kg: float
    ballistic_coeff_kg_m2: float
    chute_area_m2: float
    closure_error_kg: float
    mass_closure_ok: bool


@dataclass(frozen=True)
class EllipseResult:
    """Output of knowledge/trajectory.py landing_ellipse."""
    semi_major_km: float | None
    semi_minor_km: float | None
    feasible: bool
    constraint_violated: str | None


@dataclass(frozen=True)
class DesignPoint:
    """MDA kernel output (MDA-04). Frozen; all input parameters echoed."""
    # Identity
    scenario: str
    schema_version: str
    # Convergence metadata
    feasible: bool
    converged: bool
    convergence_iterations: int
    final_delta: float
    constraint_violated: str | None
    # Trajectory outputs
    peak_decel_g: float
    peak_heating_rate_W_m2: float  # noqa: N815  # W/m2 = Watts per square metre heating rate unit
    heat_load_J: float  # noqa: N815  # J = Joules energy unit
    shear_proxy_Pa: float  # noqa: N815  # Pa = Pascals pressure unit
    # TPS outputs
    tps_thickness_m: float
    tps_mass_kg: float
    # Mass outputs
    total_mass_kg: float
    ballistic_coeff_kg_m2: float
    recovery_mass_kg: float
    # Phase 7: was Optional under v1 (unused fixed scenario value); now populated by orbital loop.
    battery_mass_kg: float = 0.0
    solar_mass_kg: float = 0.0
    # Phase 7 v2.0 — Orbital subsystem masses (D-03; populated by mda_kernel._solve_orbital_loop)
    adcs_mass_kg: float = 0.0
    comms_mass_kg: float = 0.0
    thermal_ctrl_mass_kg: float = 0.0
    harness_mass_kg: float = 0.0
    power_margin_fraction: float = 0.0
    subsystem_mass_kg: float = 0.0
    orbital_converged: bool = False

    # v5.1 additions — Hosted_IOD HARLEM TPS + survival unit (ANALYSIS-SPEC §5)
    survival_unit_mass_kg: float = 0.0
    bondline_penetration_ratio: float = 0.0
    science_window_days: float = 0.0
    bondline_feasible: bool = True


class ConvergenceError(Exception):
    """Raised when MDA kernel does not converge within max_iterations.

    Carries the final residual vector for debugging (D-07).
    """
    def __init__(self, message: str, residual_vector: list[float]) -> None:
        super().__init__(message)
        self.residual_vector = residual_vector


@dataclass(frozen=True)
class BatteryResult:
    """Output of knowledge/power.py size_battery."""
    capacity_Wh: float  # noqa: N815  # Wh = Watt-hours energy unit
    mass_kg: float
    feasible: bool
    constraint_violated: str | None


@dataclass(frozen=True)
class SolarResult:
    """Output of knowledge/power.py size_solar_array."""
    array_area_m2: float
    mass_kg: float
    feasible: bool
    constraint_violated: str | None


@dataclass(frozen=True)
class WBSItem:
    """Single WBS cost line item. Input to knowledge/cost.wbs_cost()."""
    wbs_id: str
    description: str
    labour_hours: float
    rate_GBP_per_hour: float  # noqa: N815  # GBP = British Pounds currency unit
    hardware_cost_GBP: float  # noqa: N815  # GBP = British Pounds currency unit

    @property
    def total_GBP(self) -> float:  # noqa: N802  # GBP = British Pounds currency unit
        return self.labour_hours * self.rate_GBP_per_hour + self.hardware_cost_GBP


@dataclass(frozen=True)
class ParametricCostResult:
    """Output of knowledge/cost.parametric_cost()."""
    team_burn_GBP: float  # noqa: N815  # GBP = British Pounds currency unit
    launch_cost_GBP: float  # noqa: N815  # GBP = British Pounds currency unit
    test_cost_GBP: float  # noqa: N815  # GBP = British Pounds currency unit
    programme_margin_GBP: float  # noqa: N815  # GBP = British Pounds currency unit
    total_GBP: float  # noqa: N815  # GBP = British Pounds currency unit


@dataclass(frozen=True)
class WBSCostResult:
    """Output of knowledge/cost.wbs_cost()."""
    items: tuple[WBSItem, ...]   # frozen tuple, not list
    total_GBP: float  # noqa: N815  # GBP = British Pounds currency unit


@dataclass(frozen=True)
class ReconciliationResult:
    """Output of knowledge/cost.cost_reconciliation()."""
    parametric_GBP: float  # noqa: N815  # GBP = British Pounds currency unit
    wbs_GBP: float  # noqa: N815  # GBP = British Pounds currency unit
    delta_fraction: float        # (parametric - wbs) / max(wbs, 1.0)
    high_uncertainty: bool       # True if abs(delta_fraction) > 0.30


class AHPConsistencyError(Exception):
    """Raised when AHP consistency ratio (CR) exceeds 0.10 and allow_inconsistent_ahp is False.

    Carries the CR value for reporting (PHYS-24, FOUND-08).
    """
    def __init__(self, message: str, cr: float) -> None:
        super().__init__(message)
        self.cr = cr


@dataclass(frozen=True)
class RiskScore:
    """P×I risk score with colour band and action level (PHYS-26)."""
    probability: int       # 1–5
    impact: int            # 1–5
    score: int             # probability * impact
    colour: str            # "red" | "orange" | "yellow" | "green"
    action_level: str      # "immediate" | "monitor" | "accept"


@dataclass(frozen=True)
class TRLGapResult:
    """TRL gap against a named gate threshold (PHYS-28)."""
    current_trl: int
    gate: str              # "MCR" | "CoDR" | "SRR" | "PDR"
    required_trl: int      # MCR=2, CoDR=3, SRR=4, PDR=5
    gap: int               # required_trl - current_trl (negative means exceeds threshold)
    meets_threshold: bool


@dataclass(frozen=True)
class Requirement:
    """Single traceable system requirement (PHYS-29)."""
    req_id: str
    req_type: str          # "Performance"|"Functional"|"Interface"|"Environmental"|"Operational"|"Safety"|"Power"
    text: str
    priority: str          # "SHALL" | "WILL" | "SHOULD"
    parent_id: str | None  # None for L1; exact CTQ id string (e.g. "CTQ-01") for L2
    verification_method: str  # "Test" | "Analysis" | "Inspection" | "Demonstration"
    owner: str
    level: int             # 1 for L1, 2 for L2


# ============================================================
# Phase 5 v2.0 — Orbital Subsystem Result Dataclasses
# PHYS-31..PHYS-36. Consumed by orbit.py, power_budget.py,
# adcs.py, comms.py, thermal_orbital.py.
# ============================================================


@dataclass(frozen=True)
class OrbitalResult:
    """Output of knowledge/orbit.py orbital_period (PHYS-31).

    Bundles orbital environment scalars used by the Phase 7 dual-loop MDA.
    """
    period_s: float
    eclipse_fraction: float
    solar_flux_W_m2: float  # noqa: N815  # W/m2 = Watts per square metre solar flux unit
    radiation_dose_rate_rad_day: float  # noqa: N815  # rad/day = radiation absorbed dose per day


@dataclass(frozen=True)
class BatteryResultV2:
    """Output of knowledge/power_budget.py size_battery (PHYS-32).

    Phase 5 v2 battery sizing — distinct from v1 BatteryResult (above) which
    remains in service for the existing entry-loop MDA per backward-compat
    rule in 05-RESEARCH.md.
    """
    capacity_Wh: float  # noqa: N815  # Wh = Watt-hours energy unit
    mass_kg: float
    power_margin_fraction: float


@dataclass(frozen=True)
class SolarArrayResultV2:
    """Output of knowledge/power_budget.py size_solar_array (PHYS-32).

    Phase 5 v2 solar sizing — distinct from v1 SolarResult.
    """
    area_m2: float
    mass_kg: float
    peak_power_W: float  # noqa: N815  # W = Watts power unit


@dataclass(frozen=True)
class PowerBudgetResult:
    """Output of knowledge/power_budget.py compute_power_modes (PHYS-32)."""
    peak_W: float  # noqa: N815  # W = Watts power unit
    average_W: float  # noqa: N815  # W = Watts power unit
    eclipse_W: float  # noqa: N815  # W = Watts power unit
    energy_Wh: float  # noqa: N815  # Wh = Watt-hours energy unit


@dataclass(frozen=True)
class AdcsResult:
    """Output of knowledge/adcs.py select_adcs (PHYS-33).

    Catalogue-driven ADCS sizing result.
    """
    mass_kg: float
    avg_power_W: float  # noqa: N815  # W = Watts power unit
    peak_power_W: float  # noqa: N815  # W = Watts power unit
    trl: int
    component_name: str


@dataclass(frozen=True)
class CommsResult:
    """Output of knowledge/comms.py select_comms (PHYS-34).

    Catalogue-driven comms sizing result.
    """
    mass_kg: float
    avg_power_W: float  # noqa: N815  # W = Watts power unit
    peak_power_W: float  # noqa: N815  # W = Watts power unit
    freq_MHz: float  # noqa: N815  # MHz = Megahertz frequency unit
    trl: int
    component_name: str


@dataclass(frozen=True)
class ThermalOrbitalResult:
    """Output of knowledge/thermal_orbital.py orbital_thermal_balance (PHYS-35)."""
    equilibrium_T_K: float  # noqa: N815  # T = temperature symbol; K = Kelvin
    q_absorbed_W: float  # noqa: N815  # Q = heat symbol; W = Watts
    q_emitted_W: float  # noqa: N815  # Q = heat symbol; W = Watts
    heater_power_W: float  # noqa: N815  # W = Watts heater power unit
    thermal_ctrl_mass_kg: float


@dataclass(frozen=True)
class DeorbitResult:
    """Output of knowledge/deorbit.py compute_deorbit_budget (DEORBIT-01)."""
    delta_v_total_ms: float      # noqa: N815  # ms = metres/second ΔV unit
    delta_v_plane_ms: float      # noqa: N815  # ms = metres/second ΔV unit
    delta_v_altitude_ms: float   # noqa: N815  # ms = metres/second ΔV unit
    delta_v_targeting_ms: float  # noqa: N815  # ms = metres/second ΔV unit
    delta_v_margin_ms: float     # noqa: N815  # ms = metres/second ΔV unit
    propellant_mass_kg: float
    eip_velocity_ms: float       # noqa: N815  # ms = metres/second velocity unit
    coast_duration_min: float
    # Phase 14 gap B — atmosphere-relative speed at EIP (descending pass).
    # 0.0 = not computed (backward compatibility for callers pre-dating Phase 14).
    eip_velocity_relative_ms: float = 0.0   # noqa: N815
    transfer_apogee_alt_km: float | None = None
    transfer_perigee_alt_km: float | None = None
    entry_fpa_deg: float | None = None


@dataclass(frozen=True)
class PropulsionOption:
    name: str
    isp_s: float
    thrust_N: float  # noqa: N815  # N = Newtons force unit
    burn_power_W: float  # noqa: N815  # W = Watts power unit
    tank_type: str
    trl: int


@dataclass(frozen=True)
class PropulsionTradeResult:
    name: str
    isp_s: float
    thrust_N: float  # noqa: N815  # N = Newtons force unit
    burn_power_W: float  # noqa: N815  # W = Watts power unit
    trl: int
    propellant_mass_kg: float
    wet_mass_fraction: float
    burn_duration_s: float
    delta_v_achievable_ms: float  # noqa: N815  # ms = metres/second ΔV unit
    feasible: bool
    contact_window_covers_burn: bool
    fits_single_pass: bool  # burn_duration_s fits within the longest available contact window
    hohmann_compatible: bool = True  # burn_duration_s <= coast_duration_s; False → spiral de-orbit needed


@dataclass(frozen=True)
class CorridorResult:
    """Output of knowledge/entry_corridor.py compute_entry_corridor (CORR-01 / Phase 12).

    Placeholder: full physics implementation is delivered by Phase 12 plan 02.
    Fields are tuples-of-floats (not lists) to satisfy frozen dataclass + JSON
    serialisation via dataclasses.asdict.
    """
    velocity_sweep_ms: tuple[float, ...]
    fpa_decel_deg: tuple[float, ...]
    fpa_heat_flux_deg: tuple[float, ...]
    fpa_heat_load_deg: tuple[float, ...]
    fpa_skip_out_deg: tuple[float, ...]
    corridor_width_deg: float
    margin_decel_deg: float
    margin_heat_flux_deg: float
    margin_heat_load_deg: float
    margin_skip_out_deg: float
    nominal_fpa_deg: float
    nominal_velocity_ms: float
    tps_design_driver: str
    # NEW (Phase 25 / Plan 25-01 / D-02) — must be LAST to preserve positional
    # construction in existing tests. Sourced from the sizing trajectory at
    # compute_entry_corridor time; both None when the corridor is degenerate or
    # the trajectory has zero heating.
    q_peak_W_m2: float | None = None   # noqa: N815  # W/m2 = stagnation peak heat flux
    Q_total_J_m2: float | None = None  # noqa: N815  # J/m2 = integrated heat load


@dataclass(frozen=True)
class UncertaintyModel:
    """Monte Carlo dispersion sigmas (Phase 13 / D-07).

    Process-layer dataclass mirror of schema.mission_model.UncertaintyModel
    (Pydantic). Defaults match data/uncertainty_models.yaml.
    """
    eip_fpa_sigma_deg: float = 0.3
    eip_velocity_sigma_ms: float = 50.0  # noqa: N815  # ms = metres/second velocity unit
    eip_altitude_sigma_km: float = 2.0
    mass_sigma_pct: float = 3.0
    cd_sigma_pct: float = 5.0
    density_sigma_pct: float = 15.0
    mc_seed: int = 42


@dataclass(frozen=True)
class ContactWindow:
    """Single contact arc between spacecraft and one ground station (VIS-01 / Phase 14).

    Times are seconds relative to de-orbit burn (t=0 = EIP in trajectory coordinates).
    """
    start_s: float
    end_s: float
    phase: str    # "deorbit" | "entry" | "descent"


@dataclass(frozen=True)
class StationVisibility:
    """Per-station visibility result for one concept (VIS-01 / Phase 14).

    blackout_intervals: tuple of (start_s, end_s) pairs derived from entry_corridor.json
    where altitude_km > blackout_alt_km (default 60 km plasma sheath threshold, D-05).
    """
    windows: tuple[ContactWindow, ...]
    blackout_intervals: tuple[tuple[float, float], ...]
    max_elevation_deg: float
    total_contact_min: float


@dataclass(frozen=True)
class LaunchVehicle:
    """Single launch vehicle option from data/launch_vehicles.yaml (LAUNCH-01)."""
    name: str
    provider: str
    launch_site: str
    launch_site_lat_deg: float
    launch_site_lon_deg: float
    nominal_inclination_deg: float
    inclination_min_deg: float
    inclination_max_deg: float
    nominal_altitude_km: float
    altitude_min_km: float
    altitude_max_km: float
    max_rideshare_mass_kg: float
    cost_kGBP_estimate: float
    cadence_per_year: int
    trl: int
    notes: str = ""


@dataclass(frozen=True)
class LaunchCompatibilityResult:
    """Compatibility of one launch vehicle against the mission landing site (LAUNCH-01)."""
    vehicle_name: str
    provider: str
    launch_site: str
    nominal_inclination_deg: float
    altitude_km: float
    # Coverage geometry
    max_latitude_deg: float          # maximum latitude the orbit reaches
    landing_lat_margin_deg: float    # max_latitude - |landing_lat|; <0 means incompatible
    covers_landing_site: bool        # ground track passes over the landing zone
    ground_track_azimuth_deg: float  # track bearing over landing site (descending pass)
    # De-orbit physics
    delta_v_ms: float                # noqa: N815
    coast_duration_min: float
    entry_velocity_ms: float         # noqa: N815
    # Operational
    mass_compatible: bool            # spacecraft mass ≤ vehicle capacity
    max_rideshare_mass_kg: float
    cadence_per_year: int
    cost_kGBP_estimate: float
    trl: int
    notes: str
    overall_compatible: bool         # covers_landing_site AND mass_compatible


# ============================================================
# Phase 16 — Cost v2 Result Types
# COST-01, COST-02. Consumed by knowledge/cost_v2.py.
# ============================================================


@dataclass(frozen=True)
class TopDownResult:
    """Output of knowledge/cost_v2.compute_topdown()."""
    team_burn_GBP: float          # noqa: N815  # GBP = British Pounds currency unit
    hardware_GBP: float           # noqa: N815  # GBP = British Pounds currency unit; labour × _HARDWARE_FRACTION
    launch_cost_GBP: float        # noqa: N815  # GBP = British Pounds currency unit
    test_overhead_GBP: float      # noqa: N815  # GBP = British Pounds currency unit
    programme_margin_GBP: float   # noqa: N815  # GBP = British Pounds currency unit
    p50_GBP: float                # noqa: N815  # GBP = British Pounds currency unit
    p10_GBP: float                # noqa: N815  # GBP = British Pounds currency unit
    p90_GBP: float                # noqa: N815  # GBP = British Pounds currency unit
    # Staffing accordion data — None if staffing_profile block absent
    staffing_detail: tuple[dict[str, float | str], ...] | None


@dataclass(frozen=True)
class TrackCostResult:
    """Cost breakdown for one WBS track (A–F)."""
    track_id: str
    label: str
    labour_GBP: float             # noqa: N815  # GBP = British Pounds currency unit
    procurement_GBP: float        # noqa: N815  # GBP = British Pounds currency unit
    test_campaigns_GBP: float     # noqa: N815  # GBP = British Pounds currency unit
    process_overhead_GBP: float   # noqa: N815  # GBP = British Pounds currency unit
    total_GBP: float              # noqa: N815  # GBP = British Pounds currency unit
    floor_GBP: float              # noqa: N815  # cumulative: floor tier only
    deferred_GBP: float           # noqa: N815  # cumulative: floor + deferred
    full_GBP: float               # noqa: N815  # cumulative: all tiers


@dataclass(frozen=True)
class BottomUpResult:
    """Output of knowledge/cost_v2.compute_bottomup()."""
    tracks: tuple[TrackCostResult, ...]
    total_GBP: float              # noqa: N815  # GBP = British Pounds currency unit
    floor_total_GBP: float        # noqa: N815  # GBP = British Pounds currency unit
    deferred_total_GBP: float     # noqa: N815  # GBP = British Pounds currency unit
    full_total_GBP: float         # noqa: N815  # GBP = British Pounds currency unit


@dataclass(frozen=True)
class ReconciliationV2Result:
    """Output of knowledge/cost_v2.compute_reconciliation()."""
    topdown_p50_GBP: float        # noqa: N815  # GBP = British Pounds currency unit
    bottomup_total_GBP: float     # noqa: N815  # GBP = British Pounds currency unit
    divergence_fraction: float    # (topdown - bottomup) / max(bottomup, 1.0)
    divergence_pct: float         # abs(divergence_fraction) * 100
    programme_margin_pct: float   # (funding_env - topdown_p50) / funding_env * 100


@dataclass(frozen=True)
class MassPropertiesResult:
    """Centre-of-gravity and mass totals (Phase 24 / BUDGET-03 D-03).

    ADCS centroid fraction is treated as fixed nominal regardless of ProductSelector
    sweep (D-05): the mass changes; the geometric centroid fraction is constant at
    SRR fidelity.

    cog_margin_m and cp_from_datum_m default to None because CorridorResult does
    not currently carry centre-of-pressure data (D-06 deferred). A future phase
    will populate these when aero CP becomes available.
    """
    cog_from_datum_m: float           # noqa: N815  # m = metres from aft heatshield reference datum
    cog_wet_from_datum_m: float       # noqa: N815  # m = metres; includes propellant mass
    total_dry_mass_kg: float          # noqa: N815  # kg = kilograms
    total_wet_mass_kg: float          # noqa: N815  # kg = kilograms; dry + propellant
    cog_margin_m: float | None = None  # noqa: N815  # |CoG - CP| — None until CP available
    cp_from_datum_m: float | None = None  # noqa: N815  # m = metres; None per D-06


@dataclass(frozen=True)
class PayloadThermalBudgetResult:
    """Per-phase payload temperature bounds (Phase 24 / BUDGET-02 D-09).

    Five mission phases (Launch, Cruise, Entry bondline, Descent, Recovery). Fields
    are None when the phase does not apply to a given architecture — for example,
    cruise_T_*_K is None for architectures with no on-orbit phase. The full result
    is None for Stage_Ride and Hosted_IOD (no recovery capsule — D-11).
    """
    launch_T_min_K: float            # noqa: N815  # K = Kelvin
    launch_T_max_K: float            # noqa: N815  # K = Kelvin
    cruise_T_min_K: float | None     # noqa: N815  # K = Kelvin; None for non-orbital phases
    cruise_T_max_K: float | None     # noqa: N815  # K = Kelvin
    entry_bondline_T_K: float | None  # noqa: N815  # K = Kelvin; 1D conduction through TPS char layer
    descent_T_min_K: float | None    # noqa: N815  # K = Kelvin; post-entry radiative/convective cool-down
    recovery_T_max_K: float          # noqa: N815  # K = Kelvin; lumped-capacitance at UTTR ambient 308 K
    biology_req_min_K: float         # noqa: N815  # K = Kelvin; from vehicle.payload.temperature_limits_K[0]
    biology_req_max_K: float         # noqa: N815  # K = Kelvin; from vehicle.payload.temperature_limits_K[1]
    within_limits: bool              # True iff all non-None temperatures inside [biology_req_min_K, biology_req_max_K]


@dataclass(frozen=True)
class PointingBudgetResult:
    """Achievable pointing accuracy vs requirement (Phase 24 / BUDGET-04 D-18).

    Uses gravity-gradient torque + reaction wheel max_torque_mNm vs vehicle moment
    of inertia derived from mass and geometry (D-19). Returns None for spin-stabilised
    architectures (Stage_Ride per D-20) — caller decides per-architecture.
    """
    pointing_accuracy_deg: float      # noqa: N815  # deg; achievable 3-sigma accuracy
    pointing_requirement_deg: float   # noqa: N815  # deg; from payload requirement
    margin_deg: float | None          # noqa: N815  # deg; requirement - accuracy; positive = closes
    within_limits: bool               # True iff pointing_accuracy_deg <= pointing_requirement_deg
    method: str                       # e.g. "gravity_gradient + reaction_wheel"


@dataclass(frozen=True)
class ReentryMCResult:
    """Output of analyses/astrodynamics/reentry_ec_mc.py compute_reentry_ec_mc."""
    ec_mean: float                          # mean Ec over MC ground-track samples
    ec_p95: float                           # 95th-percentile Ec (conservative bound)
    impact_lats: tuple[float, ...]          # N impact latitudes (degrees)
    impact_lons: tuple[float, ...]          # N impact longitudes (degrees, -180..180)
    pop_densities_m2: tuple[float, ...]     # ρ_pop at each impact point (persons/m²)
    n_samples: int
    inclination_deg: float
    downrange_km: float = 1500.0


@dataclass(frozen=True)
class CuboidStabilityResult:
    """Output of analyses/aerodynamics/cuboid_stability.py compute_cuboid_stability.

    Flat-plate Newtonian Cm(α) estimate for a rectangular body in the pitch plane.
    NOTE: qualitative CG-sensitivity check only — base pressure and corner flow
    are not modelled.  See module docstring for full fidelity caveats.
    """
    alpha_deg: tuple[float, ...]           # AoA sweep (degrees)
    Cm: tuple[float, ...]                  # pitching moment coefficient (+ = nose-up)
    dCm_dalpha_per_deg: float              # stability derivative at α=0 (≈ 0 always)
    x_cp_m: float                          # aero CP from nose (= L/2, side-face centroid)
    x_cg_m: float                          # CG from nose (metres)
    static_margin: float                   # (x_CP - x_CG) / L  (positive = stable)
    stable: bool                           # True iff static_margin > 0
    max_stable_deflection_deg: float       # α range over which Cm restores (45° if stable)
    fidelity_caveat: str


@dataclass(frozen=True)
class EntryTrajectoryBand:
    """Output of analyses/aerodynamics/entry_cd_band.py compute_entry_cd_band.

    Three integrate_3dof runs bracketing the attitude-dependent Cd uncertainty:
    face-on stable (high β), nominal (current default), worst-case tumble (low β).
    """
    cd_stable: float
    cd_nominal: float
    cd_tumbling: float
    result_stable: "TrajectoryResult"
    result_nominal: "TrajectoryResult"
    result_tumbling: "TrajectoryResult"
    heat_load_ratio: float                 # heat_load_stable / heat_load_tumbling
    peak_decel_ratio: float                # peak_decel_stable / peak_decel_tumbling


@dataclass(frozen=True)
class DestructiveEntryResult:
    """Output of analyses/astrodynamics/destructive_entry.py compute_destructive_entry.

    Models uncontrolled ballistic re-entry for the Hosted_IOD cubesat (6 kg, 20 cm).
    Used to characterise aerothermal environment and debris casualty area.
    """
    peak_decel_g: float
    peak_heating_rate_W_m2: float       # noqa: N815  # W/m2 = Watts per square metre; Sutton-Graves peak
    heat_load_J: float                  # noqa: N815  # J = Joules; integrated over trajectory
    ablated_mass_fraction: float        # fraction of entry mass ablated during aeroheating
    recession_depth_m: float            # noqa: N815  # m = metres; average forebody surface recession
    surviving_mass_kg: float            # debris mass reaching ground (1 - ablated) × entry_mass
    ground_impact_velocity_ms: float    # noqa: N815  # m/s = metres per second; terminal velocity
    expected_casualty_Ec: float         # NASA-STD-8719.14 simplified Ec (dimensionless probability)
    trajectory: "TrajectoryTimeSeries | None"
    constraint_violated: str | None
    mc_result: "ReentryMCResult | None" = None        # populated when inclination_deg known
    stability_result: "CuboidStabilityResult | None" = None  # populated when cuboid dims provided
    cd_band: "EntryTrajectoryBand | None" = None      # attitude Cd sensitivity sweep


# ============================================================
# Step 4 — Cost/Schedule Result Types (Phase 27 / STEP4-01)
# ============================================================


@dataclass(frozen=True)
class SubsystemCERResult:
    """Per-subsystem parametric or analogy cost result from sscm.py."""
    subsystem: str
    mass_kg: float
    hf: float
    cer_cost_GBP: float  # noqa: N815
    pathway: str  # "sscm" or "analogy"


@dataclass(frozen=True)
class ProgrammeWrapResult:
    """SE&I / PM / PA / ATLO wrap costs from compute_programme_wraps()."""
    sei_GBP: float   # noqa: N815
    pm_GBP: float    # noqa: N815
    pa_GBP: float    # noqa: N815
    atlo_GBP: float  # noqa: N815
    total_wrap_GBP: float  # noqa: N815


@dataclass(frozen=True)
class AnalogyHeuristicResult:
    """System-level $/kg heuristic result from compute_analogy_heuristic()."""
    tier: str
    cost_gbp: float
    labour_gbp: float
    materials_gbp: float
    services_gbp: float


@dataclass(frozen=True)
class GateCommit:
    """Cumulative cost committed at one programme gate."""
    code: str
    relative_month: float
    committed_GBP: float   # noqa: N815  # cost committed up to this gate
    cumulative_GBP: float  # noqa: N815  # running total through this gate


@dataclass(frozen=True)
class ScheduleCostResult:
    """Output of compute_schedule_costs() — full milestone-cost overlay result."""
    loaded_schedule: Any  # ProgrammeScheduleBlock assembled from lumai-os files
    per_track_cost: dict[str, float]
    per_track_breakdown: dict[str, dict[str, float]]   # track → cost_type → £
    direct_cost_breakdown: dict[str, float]            # cost_type → £ across all milestones
    total_labour_GBP: float   # noqa: N815
    nre_total_GBP: float      # noqa: N815
    recurring_total_GBP: float  # noqa: N815
    programme_direct_total_GBP: float  # noqa: N815
    total_schedule_cost_GBP: float  # noqa: N815
    per_milestone_costs: tuple[dict, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ProgrammeConfigResult:
    """One named programme configuration result from compute_programme_configs()."""
    name: str
    label: str
    total_config_cost_GBP: float  # noqa: N815
    maut_score: float
    per_track_cost: dict[str, float]
    nre_total_GBP: float   # noqa: N815
    recurring_total_GBP: float  # noqa: N815
    cost_breakdown: dict[str, float]   # cost_type → £ (direct costs only)
    heritage_scenario: str
    test_philosophy: str
    mission_duration_days: int
    total_labour_GBP: float = 0.0   # noqa: N815
    per_milestone_costs: tuple[dict, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class TpsInDepthResult:
    """Output of analyses/structures/tps_response.py compute_tps_in_depth_response.

    1D Crank-Nicolson transient heat conduction through TPS from surface to backface.
    Supports instrumented TPS stretch objective: sensor depths specify thermocouple
    or pyrometer positions within the TPS layer.
    """
    sensor_depths_m: tuple[float, ...]   # noqa: N815  # m = metres from outer surface
    time_s: tuple[float, ...]            # time grid aligned with trajectory
    temperature_profiles_K: tuple[tuple[float, ...], ...]  # noqa: N815  # [sensor_idx][time_idx]
    peak_surface_temp_K: float           # noqa: N815  # K = Kelvin; max outer surface temperature
    peak_backface_temp_K: float          # noqa: N815  # K = Kelvin; max inner face temperature
    time_to_biology_limit_s: float | None  # None = biology limit never reached at backface
    surface_balance_converged: bool = True
    max_surface_balance_residual_K: float = 0.0  # noqa: N815
    max_surface_balance_iterations: int = 0
