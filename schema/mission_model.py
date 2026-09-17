from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Layer rule (per v4_upgrade/ARCHITECTURE.md §3.3 + 18-CONTEXT.md Decision 3):
# schema/ may import from core/ only — NOT from missions/, analyses/, supply/, or process/.
# Phase 23 will enforce this mechanically via import-linter.


class PhaseEnum(str, Enum):  # noqa: UP042  # StrEnum requires Python 3.11+; target is 3.10+
    MCR_prep = "MCR_prep"
    CoDR_prep = "CoDR_prep"
    SRR_prep = "SRR_prep"
    PDR_prep = "PDR_prep"
    CDR_prep = "CDR_prep"


class DecisionStatus(str, Enum):  # noqa: UP042  # StrEnum requires Python 3.11+; target is 3.10+
    open = "open"
    closed = "closed"


class SweepParam(BaseModel):
    """Scalar parameter that may optionally carry a sweep list (FOUND-06)."""

    value: float
    sweep: list[float] | None = None


class Programme(BaseModel):
    name: str
    phase: PhaseEnum
    gate_target: str
    funding_envelope_GBP: float | None = None  # noqa: N815  # GBP = British Pounds; maps to YAML key
    team_size: int | None = None
    schedule_months: float | None = None
    blended_rate_GBP: float | None = None  # noqa: N815
    launch_cost_GBP: float | None = None  # noqa: N815


class Decision(BaseModel):
    id: str
    title: str
    status: DecisionStatus
    lrc: str
    owner: str
    fallback: str | None = None
    options: list[str] | None = None


class SubsystemConfig(BaseModel):
    adcs_type: str
    comms_link_type: str
    power_architecture: str
    propulsion_type: str | None = None
    ground_network: str | None = None


class RequirementTier(BaseModel):
    """One payload temperature requirement tier with provenance."""

    min_K: float  # noqa: N815  # K = Kelvin; maps to YAML key
    max_K: float  # noqa: N815  # K = Kelvin; maps to YAML key
    max_duration_s: float | None = None
    recoverable: bool | None = None
    kind: Literal["hard_stop", "preference"] = "hard_stop"
    source: str = ""
    is_placeholder: bool = False


class RequirementEnvelope(BaseModel):
    """Tiered payload requirement envelope (science/survival/storage)."""

    name: str | None = None
    provenance: Literal["catalogue_preset", "mission_declared", "mission_derived"] | None = None
    science_quality: RequirementTier
    survival: RequirementTier
    storage: RequirementTier
    gradient_tolerance_K: float | None = None  # noqa: N815  # K = Kelvin; maps to YAML key
    data_validity: str | None = None


class PayloadBlock(BaseModel):
    """Payload subblock of vehicle: (Phase 18 Decision 2).

    biology_min_duration_days is a NEW field — first appearance in v4. It drives
    the Stage Ride biology feasibility cell in the Driver Closure Table.

    Phase 26 adds science_data_rate_kbps, data_interface_type, and
    biological_requirements so pipeline code (run.py Step 10.4b) can access
    the biology power spec via the typed model rather than raw dicts.
    """
    mass_kg: float
    volume_m3: float
    biology_min_duration_days: float
    temperature_limits_K: tuple[float, float]  # noqa: N815  # K = Kelvin
    # Phase 26 / D-12 — Hosted_IOD payload comms + biology power spec
    science_data_rate_kbps: float | None = None
    data_interface_type: str | None = None
    biological_requirements: dict[str, Any] | None = None  # keyed biology power/env spec
    requirement_envelope: RequirementEnvelope | None = None

    @model_validator(mode="after")
    def _synthesise_requirement_envelope(self) -> "PayloadBlock":
        """Lift legacy payload fields into a tiered requirement envelope."""

        if self.requirement_envelope is not None:
            current_name = (
                self.requirement_envelope.name.strip()
                if isinstance(self.requirement_envelope.name, str)
                else ""
            )
            if current_name in {"legacy_synthesized", "mission_derived"}:
                self.requirement_envelope = self.requirement_envelope.model_copy(
                    update={"name": None, "provenance": "mission_derived"}
                )
            elif self.requirement_envelope.provenance is None:
                self.requirement_envelope = self.requirement_envelope.model_copy(
                    update={"provenance": "mission_declared"}
                )
            return self

        legacy_min_k = float(min(self.temperature_limits_K))
        legacy_max_k = float(max(self.temperature_limits_K))

        def _float_or_none(value: Any) -> float | None:
            if isinstance(value, (int, float)):
                return float(value)
            return None

        biology = self.biological_requirements if isinstance(self.biological_requirements, dict) else {}
        setpoint_k = _float_or_none(biology.get("temperature_setpoint_K"))
        tolerance_k = _float_or_none(biology.get("temperature_tolerance_K"))
        if setpoint_k is not None and tolerance_k is not None and tolerance_k >= 0.0:
            science_min_k = setpoint_k - tolerance_k
            science_max_k = setpoint_k + tolerance_k
            science_source = (
                "requirement_envelope.science_quality "
                "(legacy biological_requirements.temperature_setpoint_K +/- temperature_tolerance_K)"
            )
        else:
            science_min_k = legacy_min_k
            science_max_k = legacy_max_k
            science_source = "requirement_envelope.science_quality (legacy temperature_limits_K)"

        placeholder_tier = RequirementTier(
            min_K=legacy_min_k,
            max_K=legacy_max_k,
            max_duration_s=None,
            recoverable=None,
            kind="hard_stop",
            source="",
            is_placeholder=True,
        )

        self.requirement_envelope = RequirementEnvelope(
            name=None,
            provenance="mission_derived",
            science_quality=RequirementTier(
                min_K=float(science_min_k),
                max_K=float(science_max_k),
                max_duration_s=None,
                recoverable=None,
                kind="hard_stop",
                source=science_source,
                is_placeholder=False,
            ),
            survival=placeholder_tier.model_copy(deep=True),
            storage=placeholder_tier.model_copy(deep=True),
            gradient_tolerance_K=None,
            data_validity=None,
        )
        return self

    @property
    def science_limits_K(self) -> tuple[float, float]:  # noqa: N815  # K = Kelvin
        """Compatibility view used by legacy tuple-based consumers."""

        if self.requirement_envelope is not None:
            tier = self.requirement_envelope.science_quality
            return (float(tier.min_K), float(tier.max_K))
        return (float(self.temperature_limits_K[0]), float(self.temperature_limits_K[1]))


class SubsystemCentroids(BaseModel):
    """Per-subsystem axial centroid as a fraction of vehicle length_m (Phase 24 / BUDGET-03 D-02).

    Each value is in [0.0, 1.0] where 0.0 = aft heat shield face (reference_datum) and
    1.0 = forward face. Range validation is enforced by compute_cog() at physics-evaluation
    time (Pitfall 3 in 24-RESEARCH.md) — Pydantic stays permissive so that legacy MISSION.yaml
    files without geometry_layout continue to parse.
    """
    tps_aft: float
    propulsion: float
    eps: float
    adcs: float
    payload: float
    recovery: float
    tps_forward: float


class GeometryLayout(BaseModel):
    """Geometric centroid map for CoG computation (Phase 24 / BUDGET-03 D-02).

    Fractional positions (not absolute metres) keep the layout sweep-consistent: when
    diameter_m / length_m vary across l2_trades, the centroid fractions remain valid.
    """
    reference_datum: str  # e.g. "aft_heatshield"
    subsystem_centroids: SubsystemCentroids
    propellant_tank_centroid: float


class VehicleBlock(BaseModel):
    """Vehicle: block on MissionConcept (Phase 18 Decision 2).

    Geometry + payload only in Phase 18. vehicle.subsystems product references
    are deferred to Phase 19 (SUPPLY-01). Flat MissionConcept fields
    (diameter_m, cd, etc.) COEXIST with this block until Phase 23 — preference
    chain (vehicle.* over flat) lives in the run.py vehicle-construction shim.
    """
    diameter_m: float
    length_m: float
    Cd: float  # noqa: N815  # SI symbol — drag coefficient
    nose_radius_ratio: float | None = None
    backshell_tps_frac: float | None = None
    geometry_layout: GeometryLayout | None = None  # Phase 24 / BUDGET-03 D-02
    payload: PayloadBlock


class AtmosphereParams(BaseModel):
    rho0_kg_m3: float
    hd_km: float
    T_env_K: float | None = None  # noqa: N815  # K = Kelvin; maps to YAML key


class Shared(BaseModel):
    orbit_alt_km: SweepParam | float
    inclination_deg: float | None = None
    eip_fpa_deg: float | None = None          # nominal EIP FPA (deg); drives corridor + de-orbit budget
    struct_mass_frac: SweepParam | float | None = None  # MDA-14: shared sweep axis (4 vals)
    diameter_sweep_factor: SweepParam | float | None = None  # MDA-14: scales scenario diameter_m (5 vals)
    entry_vel_offset_kms: SweepParam | float | None = None  # MDA-14: offset added to entry_velocity_kms (5 vals)
    average_power_W: float | None = None  # noqa: N815  # W = Watts; maps to YAML key
    atmosphere: AtmosphereParams | None = None


class MissionConcept(BaseModel):
    name: str
    description: str | None = None
    entry_mass_kg: float
    diameter_m: float
    height_m: float
    cd: float
    dry_mass_initial_kg: float
    payload_mass_kg: float
    avionics_mass_kg: float | None = None
    battery_mass_kg: float | None = None
    solar_mass_kg: float | None = None
    tps_material: str
    trajectory_class: str
    nose_radius_ratio: float | None = None
    struct_mass_frac: float | None = None
    backshell_tps_frac: float | None = None
    mass_growth_frac: float | None = None
    geom_vol_coeff: float | None = None
    wetted_area_factor: float | None = None
    # v2 fields
    id: str = ""
    trade_level: str = ""                            # valid values: "L1" | "L2" (Phase 19b: L2 = optimization concept; L1 = robustness-only)
    mission_duration_days: float = 0.0
    subsystems: SubsystemConfig | None = None
    l2_trades: dict[str, list[Any]] | None = None
    # ── Phase 19b (TRADES-01) — optional blocks parsed at runtime, not by Pydantic ──
    robustness_sweep: dict[str, Any] | None = None  # see analyses/arch_evidence.py + process/solution_space.py::_build_robustness_grid
    hosted_sweep: dict[str, Any] | None = None       # 2-axis full factorial: orbit_alt_km × mission_duration_days (Hosted_IOD only)
    physics_check: dict[str, Any] | None = None     # e.g. {biology_minimum_days: 28, programme_max_duration_days: 180}
    arch_evidence: dict[str, Any] | None = None     # raw dict; analyses.arch_evidence.load_arch_evidence parses it
    # Phase 18 (ARCH-01, ARCH-03, ARCH-05) — v4 architecture + vehicle: block.
    # Architecture remains compatibility provenance only; scenario identity is
    # canonical. New mission records must declare the raw key explicitly.
    architecture: str | None = None
    vehicle: VehicleBlock | None = None
    # Phase 19 (CO-03): shared orbit parameters injected by process/run.py from MissionModel.shared.
    # Default provides sensible placeholder values so factory tests can mutate concept.shared directly.
    shared: Shared = Field(default_factory=lambda: Shared(orbit_alt_km=550.0, inclination_deg=97.5))


class CTQ(BaseModel):
    id: str
    name: str
    value: Any = None
    unit: str | None = None
    expiry: str | None = None


class MOE(BaseModel):
    name: str
    weight: float


class TradeStudy(BaseModel):
    allow_inconsistent_ahp: bool = False
    selection_rule: str | None = None
    moes: list[MOE] | None = None


class MethodsTrajectory(BaseModel):
    """Trajectory method config.

    Valid `entry_integrator` values (Phase 12 / D-03):
        - "smith_ballistic"      — auto-upgraded to numeric_3dof at runtime with a warning.
        - "smith_ballistic_fast" — explicit closed-form (Smith) path.
        - "numeric_3dof"         — scipy DOP853 + nrlmsise00 (preferred for v3.0).
    """

    entry_integrator: str


class MethodsThermal(BaseModel):
    heating_relation: str
    tps_sizing_method: str


class MethodsMass(BaseModel):
    structural_method: str
    recovery_method: str
    closure_method: str


class Methods(BaseModel):
    trajectory: MethodsTrajectory
    thermal: MethodsThermal
    mass: MethodsMass


class Constraints(BaseModel):
    payload_decel_limit_g: float | None = None
    peak_heat_flux_limit_W_m2: float | None = None  # noqa: N815  # W/m² = heating rate unit; maps to YAML key
    heat_load_limit_J: float | None = None  # noqa: N815  # J = Joules; maps to YAML key
    shear_proxy_limit_Pa: float | None = None  # noqa: N815  # Pa = Pascals; maps to YAML key
    tps_backface_limit_T_K: float | None = None  # noqa: N815  # K = Kelvin; maps to YAML key
    tps_recession_margin: float | None = None
    terminal_velocity_m_s: float | None = None
    mass_closure_tolerance_frac: float | None = None
    max_mission_duration_days: float | None = None


class SolutionSpace(BaseModel):
    max_design_points: int | None = None


class Risk(BaseModel):
    """Single risk entry from MISSION.yaml risks: section (PHYS-26, PHYS-27, PHYS-28)."""
    id: str
    title: str
    condition: str         # IF clause of risk statement
    consequence: str       # THEN clause of risk statement
    probability: int       # 1–5
    impact: int            # 1–5
    owner: str
    mitigation_status: str = "open"
    trl: int | None = None


class MissionPhaseEntry(BaseModel):
    """Single phase entry for the E2E mission timeline (DEORBIT-02 / D-16)."""
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    duration_hrs: float | None = None
    duration_days: float | None = None
    duration_min: float | None = None
    altitude_start_km: float = 0.0
    altitude_end_km: float = 0.0
    phase_type: str | None = None
    owner: str | None = None
    host_role: str | None = None
    payload_role: str | None = None
    entry_condition: str | None = None
    exit_condition: str | None = None
    start_day: float | None = None
    end_day: float | None = None
    concurrent_with: str | None = None
    linked_operational_states: list[str] = Field(default_factory=list)
    interface_focus: list[str] = Field(default_factory=list)
    timing_basis: str | None = None


class RecoveryZonePoint(BaseModel):
    """One geodetic vertex of a declared recovery-zone boundary."""

    lat_deg: float = Field(ge=-90.0, le=90.0)
    lon_deg: float = Field(ge=-180.0, le=180.0)


class RecoveryZone(BaseModel):
    """Controlled-recovery target and its evidence maturity.

    The centroid is the nominal splashdown aim point.  ``boundary`` is the
    operational containment polygon; ``max_radius_km`` remains as a conservative
    circular fallback for older consumers and early screening.
    """

    id: str = "recovery_zone"
    label: str = "Recovery zone"
    centre_lat_deg: float = Field(ge=-90.0, le=90.0)
    centre_lon_deg: float = Field(ge=-180.0, le=180.0)
    max_radius_km: float = Field(gt=0.0)
    boundary: list[RecoveryZonePoint] = Field(default_factory=list)
    coastal_keepout_km: float | None = Field(default=None, ge=0.0)
    containment_probability_threshold: float = Field(default=0.95, gt=0.0, le=1.0)
    confidence_sigma: float = Field(default=2.0, gt=0.0)
    maturity: str = "provisional_screening"
    authority: str | None = None
    source_refs: list[str] = Field(default_factory=list)


class StaffingPhase(BaseModel):
    """Staffing profile entry (Phase 16 / COST-06).

    Phase 11 added the stub (role, fte, start_month, end_month).
    Phase 16 adds rate_GBP_day to support per-role daily-rate cost rollup
    in `compute_topdown` / `compute_bottomup` (CONTEXT.md D-03).
    """
    role: str
    fte: float
    start_month: float | None = None
    end_month: float | None = None
    rate_GBP_day: float | None = None  # noqa: N815  # GBP = British Pounds; maps to YAML key


# ── Step 4 cost / schedule schema types (Phase 27 / STEP4-01) ─────────────


class MautDimensionComponent(BaseModel):
    """One column contribution in a composite MAUT dimension."""

    model_config = ConfigDict(extra="ignore")

    column: str
    min_val: float
    max_val: float
    direction: Literal["higher_better", "lower_better"]


class MautDimension(BaseModel):
    """One MAUT dimension declaration from maut_weights.dimensions."""

    model_config = ConfigDict(extra="ignore")

    name: str
    weight: float
    source: Literal["column", "computed_schedule_confidence", "composite"]
    column: str | None = None
    min_val: float | None = None
    max_val: float | None = None
    direction: Literal["higher_better", "lower_better"] | None = None
    components: list[MautDimensionComponent] = Field(default_factory=list)


class MautWeights(BaseModel):
    """Generic MAUT dimension specifications (v11.0 — replaces fixed named fields)."""

    model_config = ConfigDict(extra="ignore")

    dimensions: list[MautDimension]

    @model_validator(mode="after")
    def _weights_sum_to_one(self) -> "MautWeights":
        total = sum(d.weight for d in self.dimensions)
        if abs(total - 1.0) > 0.01:
            raise ValueError(
                f"maut_weights.dimensions weights must sum to 1.0, got {total:.4f}"
            )
        return self


class SubsystemSpec(BaseModel):
    """One subsystem entry from cost_rates_GBP.subsystem_manifest."""

    model_config = ConfigDict(extra="ignore")

    name: str
    mass_driver_column: str
    cer_a_kusd: float | None = None
    cer_b: float | None = None
    hf: float
    pathway: Literal["sscm", "analogy"]
    analogy_cost_GBP_per_kg: float | None = None  # noqa: N815


_DIRECT_COST_TYPES = Literal[
    "procurement", "subcontract", "test_facility", "consumables",
    "regulatory", "infrastructure", "insurance", "travel",
]
_CONFIDENCE_LEVELS = Literal["CONFIRMED", "PRELIMINARY", "ASSUMED"]


class DirectCostItem(BaseModel):
    """Typed direct cost entry attached to one lumai-os milestone."""

    model_config = ConfigDict(extra="ignore")

    type: _DIRECT_COST_TYPES  # type: ignore[valid-type]
    amount_GBP: float  # noqa: N815
    description: str
    confidence: _CONFIDENCE_LEVELS  # type: ignore[valid-type]


class MilestoneCost(BaseModel):
    """Cost overlay for one lumai-os milestone (indexed by milestone code)."""

    model_config = ConfigDict(extra="ignore")

    headcount: int
    nre: bool
    direct_costs: list[DirectCostItem] = Field(default_factory=list)


class ProgrammeDirectCost(BaseModel):
    """Programme-level cost item not tied to a specific milestone."""

    model_config = ConfigDict(extra="ignore")

    type: _DIRECT_COST_TYPES  # type: ignore[valid-type]
    amount_GBP: float  # noqa: N815
    description: str
    confidence: _CONFIDENCE_LEVELS  # type: ignore[valid-type]
    gate_commit: str | None = None


class CostModelBlock(BaseModel):
    """Parsed cost_model: YAML block — overlay on lumai-os milestones."""

    model_config = ConfigDict(extra="ignore")

    lumai_os_path: str
    cost_rates_GBP: dict[str, Any]  # noqa: N815  # raw dict — contains roles sub-dict
    milestone_costs: dict[str, MilestoneCost] = Field(default_factory=dict)
    programme_direct_costs: list[ProgrammeDirectCost] = Field(default_factory=list)


class ProgrammeWraps(BaseModel):
    """Programme-level cost wrap rates (% of hardware cost)."""

    model_config = ConfigDict(extra="ignore")

    sei_pct: float
    pm_pct: float
    pa_pct: float
    atlo_pct: float


class ReuseAssumptions(BaseModel):
    """Returnability parameters for NRE amortisation / learning curve."""

    model_config = ConfigDict(extra="ignore")

    return_cycles: int
    learning_curve: float


class ProgrammeConfiguration(BaseModel):
    """One named programme configuration for the CPP scatter sweep."""

    model_config = ConfigDict(extra="ignore")

    name: str
    label: str
    headcount_scale: float
    heritage_scenario: str
    test_philosophy: str
    regulatory_strategy: str
    mission_duration_days: int


class CostRates(BaseModel):
    """Blended labour and overhead rates (Phase 16 / COST-06).

    Phase 11 added blended_GBP_hr only. Phase 16 adds contingency_pct,
    overhead_rate_pct, and test_campaign_day_rate_GBP for the cost_v2 view layer.
    Phase 27 / Step 4 adds heritage_factors, programme_wraps, heritage_presets,
    subsystem_manifest, and analogy/CER scalars.
    """

    model_config = ConfigDict(extra="ignore")

    blended_GBP_hr: float | None = None  # noqa: N815  # GBP = British Pounds; maps to YAML key
    contingency_pct: float | None = None
    overhead_rate_pct: float | None = None
    test_campaign_day_rate_GBP: float | None = None  # noqa: N815  # GBP = British Pounds; maps to YAML key
    # Step 4 extensions
    heritage_factors: dict[str, float] | None = None
    programme_wraps: ProgrammeWraps | None = None
    heritage_presets: dict[str, dict[str, float] | None] | None = None
    subsystem_manifest: list[SubsystemSpec] | None = None
    analogy_tier: str | None = None
    cer_factor: float | None = None
    cer_alpha: float | None = None
    fx_usd_to_gbp: float | None = None


class LaunchCosts(BaseModel):
    """Launch provider + cost (Phase 16 / COST-06).

    Phase 11 added provider/cost_GBP only. Phase 16 adds schedule, rideshare,
    itar_restricted to support the launch-block presentation in Section D.
    """
    provider: str | None = None
    cost_GBP: float | None = None  # noqa: N815  # GBP = British Pounds; maps to YAML key
    schedule: str | None = None
    rideshare: bool | None = None
    itar_restricted: bool | None = None


class UncertaintyModel(BaseModel):
    """MC dispersion sigmas (Phase 13 hook, schema-only stub / D-19).

    Default values mirror data/uncertainty_models.yaml.
    """
    eip_fpa_sigma_deg: float = 0.3
    eip_velocity_sigma_ms: float = 50.0  # noqa: N815  # ms = metres/second velocity unit
    eip_altitude_sigma_km: float = 2.0
    mass_sigma_pct: float = 3.0
    cd_sigma_pct: float = 5.0
    density_sigma_pct: float = 15.0
    mc_seed: int = 42


class UncertaintyModelSchema(BaseModel):
    """Partial UncertaintyModel for per-concept overrides — all fields Optional (Phase 17 / D-03).

    Mirrors UncertaintyModel sigma fields, but every field is Optional so a concept
    only needs to specify the sigmas it wants to override. ``mc_seed`` is NOT included:
    reproducibility requires programme-global seed only.
    """

    model_config = ConfigDict(extra="ignore")
    eip_fpa_sigma_deg: float | None = None
    eip_velocity_sigma_ms: float | None = None  # noqa: N815  # ms = metres/second velocity unit
    eip_altitude_sigma_km: float | None = None
    mass_sigma_pct: float | None = None
    cd_sigma_pct: float | None = None
    density_sigma_pct: float | None = None


class UncertaintyModelOverrides(BaseModel):
    """Per-concept uncertainty model overrides (Phase 17 / D-03).

    Keyed by concept name (arbitrary string).  Each value is a partial
    UncertaintyModel — concept names like ``Stage_Ride`` / ``Free_Flyer`` are
    accepted as extra fields (``extra='allow'``) so unknown concepts do not raise.
    Values are surfaced via ``__pydantic_extra__`` (Pydantic v2 mechanism).
    """

    model_config = ConfigDict(extra="allow")


class SpacecraftBusOption(BaseModel):
    """Single spacecraft bus entry — shared schema for cubesat_platforms and spacecraft_bus_options."""
    vendor: str
    model: str
    dry_mass_kg: float
    prop_system: str
    isp_s: float | None = None
    max_prop_kg: float
    avg_power_W: float  # noqa: N815  # W = Watts; maps to YAML key
    adcs_pointing_deg: float
    trl: int
    # Interface/operations fields are optional only while supplier data is incomplete.
    # Analysis modules must surface an OPEN result rather than infer an allowance.
    form_factor: str | None = None      # e.g. "6U", "8U", "16U", "ESPA"
    thrust_N: float | None = None       # noqa: N815  # N = Newtons; critical for continuous-thrust ConOps
    burn_power_W: float | None = None   # noqa: N815
    orbit_alt_km: float | None = None
    available_payload_volume_U: float | None = None  # noqa: N815
    max_payload_mass_kg: float | None = None
    integration_cost_gbp: dict[str, Any] | None = None
    integration_schedule_weeks: float | None = None
    carrier_wet_mass_kg: float | None = None
    carrier_thermal_energy_j: float | None = None
    carrier_battery_energy_wh: float | None = None
    carrier_navigation_covariance_trace_m2: float | None = None
    source: str | None = None           # data provenance / citation
    onorbit_comms: dict[str, Any] | None = None  # downlink specs for science data budget


class MissionModel(BaseModel):
    """Root Pydantic v2 model for MISSION.yaml."""

    model_config = ConfigDict(populate_by_name=True)

    programme: Programme
    decisions: list[Decision] | None = None
    missions: list[MissionConcept]
    shared: Shared
    ctqs: list[CTQ] | None = None
    trade_study: TradeStudy | None = None
    methods: Methods
    constraints: Constraints | None = None
    solution_space: SolutionSpace | None = None
    risks: list[Risk] | None = None
    # ── Phase 11 v3 Optional blocks (MISSION-01, EXPORT-03 / D-19) ─────────
    mission_phases: list[MissionPhaseEntry] | None = None
    recovery_zone: RecoveryZone | None = None
    staffing_profile: list[StaffingPhase] | None = None
    cost_rates_GBP: CostRates | None = None  # noqa: N815  # GBP = British Pounds; maps to YAML key
    launch: LaunchCosts | None = None
    wbs_tracks: dict[str, Any] | None = None
    uncertainty_model: UncertaintyModel | None = None
    spacecraft_bus_options: list[SpacecraftBusOption] | None = None
    cubesat_platforms: list[SpacecraftBusOption] | None = None
    # ── Phase 17 (D-03) — per-concept uncertainty model overrides ─────────
    uncertainty_model_overrides: UncertaintyModelOverrides | None = None
    # ── Step 4 / Phase 27 — cost/schedule/MAUT ────────────────────────────
    cost_model: CostModelBlock | None = None
    programme_configurations: list[ProgrammeConfiguration] = Field(default_factory=list)
    maut_weights: MautWeights | None = None
    reuse_assumptions: ReuseAssumptions | None = None
