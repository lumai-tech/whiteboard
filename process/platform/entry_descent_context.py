"""T2 stable-ID selection and immutable context for Hosted Demonstrator Return.

This is platform orchestration, not a physics implementation or an API projection.
It intentionally does not alter the legacy selection adapters while the end-state
path has no materialised numerical records to serve.
"""

from __future__ import annotations

import json
import math
import threading
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

from schema.entry_descent import (
    EntryDescentAnalysisContext,
    EntryDescentIdentity,
    EntryDescentRunSelection,
    InputDigest,
)
from schema.oed import (
    CorrelatedSamplingPlan,
    EntryInterfaceDefinition,
    EntryVehicleModel,
    EnvironmentModel,
    FlatTerrainModel,
    InjectionEnvelope,
    OrbitalAccessScreeningRequest,
    ParachuteDescentSystem,
    RecoveryAreaModel,
    WindLayer,
)

_LAUNCH_DIRECTORY = Path("data/catalogue/launch")
_RECOVERY_PACKAGE_PATH = Path("data/catalogue/recovery/entry_descent_packages.yaml")
_TPS_KINETICS_PATH = Path("data/catalogue/tps/l2_material_kinetics.yaml")
_TPS_MATERIAL_PATH = Path("data/catalogue/tps/ablative_materials.yaml")
_TPS_PROFILE_PATH = Path("data/catalogue/tps/entry_descent_profiles.yaml")
_PROPULSION_PROFILE_PATH = Path("data/catalogue/propulsion/entry_descent_requirement_profiles.yaml")
_MODEL_VERSIONS = (
    "entry-descent-context-v1",
    "entry-descent-q2-geometry-sensitivity-v1",
    "entry-descent-u3-tps-propulsion-evidence-v1",
)


class EntryDescentSelectionError(ValueError):
    """A reviewed end-state selection cannot be resolved safely."""


@dataclass(frozen=True)
class ReviewedLaunchProduct:
    """A launch catalogue product exposed by its stable product tag."""

    product_id: str
    display_name: str
    source_path: str
    source_digest: str
    nominal_altitude_km: float | None
    nominal_inclination_deg: float | None
    minimum_altitude_km: float | None
    maximum_altitude_km: float | None
    minimum_inclination_deg: float | None
    maximum_inclination_deg: float | None
    bound_basis: str


@dataclass(frozen=True)
class ReviewedContainmentCriterion:
    """Declared population criterion, explicitly limited to F0 screening."""

    required_fraction: float
    confidence_level: float
    confidence_method: str
    basis: str


@dataclass(frozen=True)
class ReviewedInterfaceHeadingPolicy:
    """Declared geometry-retention policy for the preliminary heading corridor."""

    retained_clearance_fraction: float
    convention: str
    basis: str


@dataclass(frozen=True)
class ReviewedEntryAngleSensitivityPlan:
    """Controlled FPA-only populations for the Q2 architecture screen."""

    half_widths_deg: tuple[float, ...]
    case_count_per_population: int
    basis: str
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class ReviewedRecoveryPackage:
    """A recovery package selected by stable recovery-area/package ID."""

    package_id: str
    display_name: str
    maturity: str
    source_path: str
    source_digest: str
    scenario_keys: tuple[str, ...]
    body_ids: tuple[str, ...]
    containment_criterion: ReviewedContainmentCriterion | None
    interface_heading_policy: ReviewedInterfaceHeadingPolicy | None
    q1_access_atlas_screening: dict[str, Any]
    entry_angle_sensitivity: ReviewedEntryAngleSensitivityPlan


@dataclass(frozen=True)
class ReviewedTPSResponseProfile:
    """Immutable screening configuration for body-scoped TPS response."""

    profile_id: str
    source_path: str
    source_digest: str
    selected_material_id: str
    requested_method: str
    allocated_tps_mass_kg: float
    allocation_basis: str
    protected_area_basis: str
    initial_temperature_k: float
    initial_thickness_m: float
    min_thickness_m: float
    max_thickness_m: float
    temperature_tolerance_k: float
    thickness_tolerance_m: float
    max_iterations: int
    maturity: str
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class ReviewedEntryStateErrorAllocation:
    """One reviewed F0 source bound and its declared interface propagation."""

    source: str
    lower: float
    upper: float
    unit: str
    propagation_method: str
    epoch_s: float
    along_track_m: float
    cross_track_m: float
    altitude_m: float
    speed_m_s: float
    flight_path_angle_deg: float
    heading_deg: float
    covariance_contribution_basis: str
    architecture_response: str
    verification_method: str


@dataclass(frozen=True)
class ReviewedPropulsionRequirementProfile:
    """Immutable non-candidate constraints for the T7 requirement derivation."""

    profile_id: str
    source_path: str
    source_digest: str
    maximum_manoeuvre_duration_s: float
    maximum_longitudinal_acceleration_m_s2: float
    execution_delta_v_error_m_s: float
    state_knowledge_delta_v_m_s: float
    reserve_fraction: float
    reference_exhaust_velocity_m_s: float
    timing_error_s: float
    pointing_error_deg: float
    post_burn_flight_path_angle_error_deg: float
    vehicle_mass_min_kg: float
    vehicle_mass_max_kg: float
    burn_time_resolution_s: float
    valve_transient_duration_s: float
    design_region_grid_count: int
    entry_state_error_allocations: tuple[ReviewedEntryStateErrorAllocation, ...]
    pre_burn_covariance_reference: str
    manoeuvre_set_reference: str
    corridor_reference: str
    corridor_version: str
    required_confidence_level: float
    confidence_method: str
    reconstruction_deadline_s: float
    irrevocable_entry_condition: str
    basis: str
    maturity: str
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class ReviewedRecoveryInputs:
    """Package inputs compiled once at T2 and consumed by later end-state stages."""

    recovery_area: RecoveryAreaModel
    entry_interface: EntryInterfaceDefinition
    entry_vehicle: EntryVehicleModel
    orbital_access: OrbitalAccessScreeningRequest
    insertion_tolerance: InjectionEnvelope
    environment: EnvironmentModel
    descent_system: ParachuteDescentSystem
    wind_mode: str
    wind_layers: tuple[WindLayer, ...]
    wind_maturity: str
    wind_source: str
    wind_limitations: tuple[str, ...]
    terrain: FlatTerrainModel
    coupled_dispersion: CorrelatedSamplingPlan
    tps_response: ReviewedTPSResponseProfile
    propulsion_requirement: ReviewedPropulsionRequirementProfile


@dataclass(frozen=True)
class EntryDescentSelectionOptions:
    """Reviewed choices and an explicit workspace starting selection.

    The default is catalogued using the same stable IDs as an explicit request.
    It is never inferred from a label and it does not relax resolver validation.
    """

    launch_products: tuple[ReviewedLaunchProduct, ...]
    recovery_packages: tuple[ReviewedRecoveryPackage, ...]
    default_selection: EntryDescentRunSelection


@dataclass(frozen=True)
class ResolvedEntryDescentContext:
    """One immutable context plus the reviewed selections that produced it."""

    context: EntryDescentAnalysisContext
    launch_product: ReviewedLaunchProduct
    recovery_package: ReviewedRecoveryPackage
    recovery_inputs: ReviewedRecoveryInputs


class EntryDescentContextCache:
    """Restore only a complete, validated T2 context—never a partial record.

    T2 has no numerical records to cache. T8 will use this same complete-context
    key when it atomically stores the fully materialised result set.
    """

    def __init__(self, root: Path | str = ".") -> None:
        self._root = Path(root)
        self._lock = threading.Lock()
        self._complete_runs: dict[str, ResolvedEntryDescentContext] = {}

    def resolve(self, selection: EntryDescentRunSelection) -> ResolvedEntryDescentContext:
        """Resolve and restore a complete immutable context on an exact key hit."""

        resolved = resolve_entry_descent_context(selection, root=self._root)
        key = entry_descent_run_key(resolved.context)
        with self._lock:
            cached = self._complete_runs.get(key)
            if cached is not None:
                return cached
            self._complete_runs[key] = resolved
        return resolved

    def restore(self, context: EntryDescentAnalysisContext) -> ResolvedEntryDescentContext | None:
        """Restore the full context only when its identity is exactly current."""

        with self._lock:
            cached = self._complete_runs.get(entry_descent_run_key(context))
        if cached is None or cached.context != context:
            return None
        return cached


def entry_descent_selection_options(root: Path | str = ".") -> EntryDescentSelectionOptions:
    """Load reviewed choice projections, rejecting duplicate stable identifiers."""

    root_path = Path(root)
    launches = _launch_products(root_path)
    recoveries = _recovery_packages(root_path)
    default_selection = _default_selection(root_path, launches, recoveries)
    return EntryDescentSelectionOptions(
        launch_products=launches,
        recovery_packages=recoveries,
        default_selection=default_selection,
    )


def resolve_entry_descent_context(
    selection: EntryDescentRunSelection,
    *,
    root: Path | str = ".",
) -> ResolvedEntryDescentContext:
    """Resolve one explicit selection before numerical execution may begin.

    There is deliberately no default, label matching or retained prior selection.
    The returned run ID is deterministic over every selection/source/model input.
    """

    root_path = Path(root)
    options = entry_descent_selection_options(root_path)
    launch = _select_unique(options.launch_products, selection.launch_product_id, "launch product")
    recovery = _select_unique(options.recovery_packages, selection.recovery_package_id, "recovery package")
    _require_applicability(selection, recovery)
    scenario_path = _safe_relative_path(root_path, recovery.source_path)
    scenario = _load_mapping(scenario_path, recovery.source_path)
    tps_profile = _tps_response_profile(root_path, selection)
    propulsion_profile = _propulsion_requirement_profile(root_path, selection)
    recovery_inputs = _compile_recovery_inputs(selection, recovery, scenario, tps_profile, propulsion_profile)

    dependency_digests = _dependency_digests(
        selection=selection,
        launch=launch,
        recovery=recovery,
        scenario=scenario,
        scenario_digest=_digest_file(scenario_path),
        tps_material_digest=_digest_file(_safe_relative_path(root_path, str(_TPS_MATERIAL_PATH))),
        tps_kinetics_digest=_digest_file(_safe_relative_path(root_path, str(_TPS_KINETICS_PATH))),
        tps_profile=tps_profile,
        propulsion_profile=propulsion_profile,
    )
    run_id = _run_id(selection, dependency_digests)
    identity = EntryDescentIdentity(
        run_id=run_id,
        scenario_key=selection.scenario_key,
        body_id=selection.body_id,
        launch_product_id=selection.launch_product_id,
        recovery_package_id=selection.recovery_package_id,
        model_versions=_MODEL_VERSIONS,
        dependency_digests=dependency_digests,
    )
    digest_by_name = {item.name: item.digest for item in dependency_digests}
    context = EntryDescentAnalysisContext(
        identity=identity,
        mission_tolerance_digest=digest_by_name["mission_tolerance"],
        deployment_mass_digest=digest_by_name["deployment_mass"],
        environment_digest=digest_by_name["environment"],
        tps_input_digest=digest_by_name["tps_inputs"],
    )
    return ResolvedEntryDescentContext(
        context=context,
        launch_product=launch,
        recovery_package=recovery,
        recovery_inputs=recovery_inputs,
    )


def entry_descent_run_key(context: EntryDescentAnalysisContext) -> str:
    """Return the complete-result cache key; individual-record keys do not exist."""

    return context.identity.run_id


def _launch_products(root: Path) -> tuple[ReviewedLaunchProduct, ...]:
    directory = root / _LAUNCH_DIRECTORY
    if not directory.is_dir():
        raise EntryDescentSelectionError(f"launch catalogue directory is missing: {_LAUNCH_DIRECTORY}")
    products: list[ReviewedLaunchProduct] = []
    for path in sorted(directory.glob("*.yaml")):
        relative_path = str(path.relative_to(root))
        payload = _load_mapping(path, relative_path)
        entries = payload.get("products")
        if not isinstance(entries, list):
            raise EntryDescentSelectionError(f"{relative_path}: products must be a list")
        for entry in entries:
            if not isinstance(entry, dict):
                raise EntryDescentSelectionError(f"{relative_path}: product must be a mapping")
            product_id = _required_string(entry, "tag", relative_path)
            display_name = _required_string(entry, "model", relative_path)
            performance = entry.get("performance")
            if not isinstance(performance, dict):
                raise EntryDescentSelectionError(f"{relative_path}: {product_id} lacks performance data")
            products.append(
                ReviewedLaunchProduct(
                    product_id=product_id,
                    display_name=display_name,
                    source_path=relative_path,
                    source_digest=_digest_file(path),
                    nominal_altitude_km=_optional_number(performance, "nominal_altitude_km", relative_path),
                    nominal_inclination_deg=_optional_number(performance, "nominal_inclination_deg", relative_path),
                    minimum_altitude_km=_optional_number(performance, "altitude_min_km", relative_path),
                    maximum_altitude_km=_optional_number(performance, "altitude_max_km", relative_path),
                    minimum_inclination_deg=_optional_number(performance, "inclination_min_deg", relative_path),
                    maximum_inclination_deg=_optional_number(performance, "inclination_max_deg", relative_path),
                    bound_basis="catalogue_quoted",
                )
            )
    _require_unique_ids(products, "product_id", "launch product")
    return tuple(sorted(products, key=lambda product: product.product_id))


def _recovery_packages(root: Path) -> tuple[ReviewedRecoveryPackage, ...]:
    path = root / _RECOVERY_PACKAGE_PATH
    payload = _load_mapping(path, str(_RECOVERY_PACKAGE_PATH))
    entries = payload.get("recovery_packages")
    if not isinstance(entries, list):
        raise EntryDescentSelectionError(f"{_RECOVERY_PACKAGE_PATH}: recovery_packages must be a list")
    atlas_screening = _q1_access_atlas_screening(
        _mapping_value(payload, "q1_access_atlas_screening"),
        str(_RECOVERY_PACKAGE_PATH),
    )
    entry_angle_sensitivity = _entry_angle_sensitivity_plan(
        _mapping_value(payload, "q2_entry_angle_sensitivity_screening"),
        str(_RECOVERY_PACKAGE_PATH),
    )
    packages: list[ReviewedRecoveryPackage] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise EntryDescentSelectionError(f"{_RECOVERY_PACKAGE_PATH}: recovery package must be a mapping")
        package_id = _required_string(entry, "id", str(_RECOVERY_PACKAGE_PATH))
        source_path = _required_string(entry, "scenario_path", str(_RECOVERY_PACKAGE_PATH))
        _safe_relative_path(root, source_path)
        packages.append(
            ReviewedRecoveryPackage(
                package_id=package_id,
                display_name=_required_string(entry, "display_name", str(_RECOVERY_PACKAGE_PATH)),
                maturity=_required_string(entry, "maturity", str(_RECOVERY_PACKAGE_PATH)),
                source_path=source_path,
                source_digest=_digest_file(root / _RECOVERY_PACKAGE_PATH),
                scenario_keys=_string_tuple(entry, "scenario_keys", str(_RECOVERY_PACKAGE_PATH)),
                body_ids=_string_tuple(entry, "body_ids", str(_RECOVERY_PACKAGE_PATH)),
                containment_criterion=(
                    _containment_criterion(entry, str(_RECOVERY_PACKAGE_PATH))
                    if "containment_criterion" in entry
                    else None
                ),
                interface_heading_policy=(
                    _interface_heading_policy(entry, str(_RECOVERY_PACKAGE_PATH))
                    if "interface_heading_policy" in entry
                    else None
                ),
                q1_access_atlas_screening=atlas_screening,
                entry_angle_sensitivity=entry_angle_sensitivity,
            )
        )
    _require_unique_ids(packages, "package_id", "recovery package")
    return tuple(sorted(packages, key=lambda package: package.package_id))


def _default_selection(
    root: Path,
    launches: tuple[ReviewedLaunchProduct, ...],
    recoveries: tuple[ReviewedRecoveryPackage, ...],
) -> EntryDescentRunSelection:
    """Load and validate the reviewed workspace starting selection fail-closed."""

    label = str(_RECOVERY_PACKAGE_PATH)
    payload = _load_mapping(root / _RECOVERY_PACKAGE_PATH, label)
    raw_selection = payload.get("default_selection")
    if not isinstance(raw_selection, dict):
        raise EntryDescentSelectionError(f"{label}: default_selection must be a mapping")
    try:
        selection = EntryDescentRunSelection.model_validate(raw_selection)
    except ValueError as error:
        raise EntryDescentSelectionError(f"{label}: invalid default_selection: {error}") from error
    _select_unique(launches, selection.launch_product_id, "launch product")
    recovery = _select_unique(recoveries, selection.recovery_package_id, "recovery package")
    _require_applicability(selection, recovery)
    return selection


def _dependency_digests(
    *,
    selection: EntryDescentRunSelection,
    launch: ReviewedLaunchProduct,
    recovery: ReviewedRecoveryPackage,
    scenario: dict[str, Any],
    scenario_digest: str,
    tps_material_digest: str,
    tps_kinetics_digest: str,
    tps_profile: ReviewedTPSResponseProfile,
    propulsion_profile: ReviewedPropulsionRequirementProfile,
) -> tuple[InputDigest, ...]:
    state = _selected_deorbit_state(scenario, selection.body_id)
    geographic_entry = _mapping_value(state, "geographic_entry")
    geographic_descent = _mapping_value(state, "geographic_descent")
    body_states = [
        phase.get("state", {}) for phase in _phase_mappings(scenario) if phase.get("body_id") == selection.body_id
    ]
    return tuple(
        InputDigest(name=name, digest=digest)
        for name, digest in sorted(
            {
                "deployment_mass": _canonical_digest(body_states),
                "environment": _canonical_digest(
                    {"entry": geographic_entry.get("environment"), "descent": geographic_descent}
                ),
                "launch_catalogue": launch.source_digest,
                "mission_tolerance": _canonical_digest(
                    {
                        "orbital_access_screening": state.get("orbital_access_screening"),
                        "insertion_envelope": _mapping_value(
                            _mapping_value(state, "finite_burn_screening"), "injection_envelope"
                        ),
                    }
                ),
                "model_version_set": _canonical_digest(_MODEL_VERSIONS),
                "recovery_package_catalogue": recovery.source_digest,
                "recovery_scenario": scenario_digest,
                "tps_inputs": _canonical_digest(
                    {
                        "vehicle": geographic_entry.get("vehicle"),
                        "environment": geographic_entry.get("environment"),
                        "material_catalogue": tps_material_digest,
                        "kinetics_catalogue": tps_kinetics_digest,
                        "response_profile": {
                            "id": tps_profile.profile_id,
                            "digest": tps_profile.source_digest,
                        },
                    }
                ),
                "tps_kinetics_catalogue": tps_kinetics_digest,
                "tps_material_catalogue": tps_material_digest,
                "tps_response_profile": tps_profile.source_digest,
                "propulsion_requirement_profile": propulsion_profile.source_digest,
            }.items()
        )
    )


def _compile_recovery_inputs(
    selection: EntryDescentRunSelection,
    recovery: ReviewedRecoveryPackage,
    scenario: dict[str, Any],
    tps_profile: ReviewedTPSResponseProfile,
    propulsion_profile: ReviewedPropulsionRequirementProfile,
) -> ReviewedRecoveryInputs:
    key = scenario.get("key")
    if not isinstance(key, dict) or key.get("slug") != selection.scenario_key:
        raise EntryDescentSelectionError("recovery package scenario does not match the selected scenario key")
    body_ids = {body.get("id") for body in scenario.get("bodies", []) if isinstance(body, dict)}
    if selection.body_id not in body_ids:
        raise EntryDescentSelectionError("selected body is not present in the recovery package scenario")
    state = _selected_deorbit_state(scenario, selection.body_id)
    descent = _mapping_value(state, "geographic_descent")
    recovery_area = _mapping_value(descent, "recovery_area")
    if recovery_area.get("area_id") != recovery.package_id:
        raise EntryDescentSelectionError("recovery package ID does not match its declared recovery-area ID")
    try:
        orbital_access = OrbitalAccessScreeningRequest.model_validate(_mapping_value(state, "orbital_access_screening"))
        insertion_tolerance = InjectionEnvelope.model_validate(
            _mapping_value(_mapping_value(state, "finite_burn_screening"), "injection_envelope")
        )
        if orbital_access.body_id != selection.body_id:
            raise EntryDescentSelectionError("orbital-access input body does not match the selected body")
        geographic_entry = _mapping_value(state, "geographic_entry")
        environment = EnvironmentModel.model_validate(_mapping_value(geographic_entry, "environment"))
        wind_layers = descent.get("wind_layers")
        if not isinstance(wind_layers, list):
            raise EntryDescentSelectionError("recovery package geographic descent requires wind_layers")
        wind_limitations = descent.get("wind_limitations", ())
        if not isinstance(wind_limitations, list) or not all(isinstance(item, str) for item in wind_limitations):
            raise EntryDescentSelectionError("recovery package wind limitations must be a string list")
        return ReviewedRecoveryInputs(
            recovery_area=RecoveryAreaModel.model_validate(recovery_area),
            entry_interface=orbital_access.entry_interface,
            entry_vehicle=EntryVehicleModel.model_validate(geographic_entry["vehicle"]),
            orbital_access=orbital_access,
            insertion_tolerance=insertion_tolerance,
            environment=environment,
            descent_system=ParachuteDescentSystem.model_validate(_mapping_value(descent, "descent_system")),
            wind_mode=_required_string(descent, "wind_mode", "geographic_descent"),
            wind_layers=tuple(WindLayer.model_validate(item) for item in wind_layers),
            wind_maturity=_required_string(descent, "wind_maturity", "geographic_descent"),
            wind_source=_required_string(descent, "wind_source", "geographic_descent"),
            wind_limitations=tuple(wind_limitations),
            terrain=FlatTerrainModel.model_validate(_mapping_value(descent, "terrain")),
            coupled_dispersion=CorrelatedSamplingPlan.model_validate(_mapping_value(state, "coupled_dispersion")),
            tps_response=tps_profile,
            propulsion_requirement=propulsion_profile,
        )
    except (KeyError, ValueError) as error:
        raise EntryDescentSelectionError(
            f"recovery package scenario has invalid entry/recovery inputs: {error}"
        ) from error


def _tps_response_profile(root: Path, selection: EntryDescentRunSelection) -> ReviewedTPSResponseProfile:
    """Select one explicit profile; there is no legacy-MISSION fallback."""

    path = root / _TPS_PROFILE_PATH
    payload = _load_mapping(path, str(_TPS_PROFILE_PATH))
    profiles = payload.get("profiles")
    if not isinstance(profiles, list):
        raise EntryDescentSelectionError(f"{_TPS_PROFILE_PATH}: profiles must be a list")
    matches = [
        item
        for item in profiles
        if isinstance(item, dict)
        and selection.scenario_key in _string_tuple(item, "scenario_keys", str(_TPS_PROFILE_PATH))
        and selection.body_id in _string_tuple(item, "body_ids", str(_TPS_PROFILE_PATH))
    ]
    if len(matches) != 1:
        raise EntryDescentSelectionError("selected scenario/body requires exactly one reviewed TPS response profile")
    profile = matches[0]
    label = str(_TPS_PROFILE_PATH)
    minimum = _required_positive_number(profile, "min_thickness_m", label)
    initial = _required_positive_number(profile, "initial_thickness_m", label)
    maximum = _required_positive_number(profile, "max_thickness_m", label)
    if not minimum <= initial <= maximum:
        raise EntryDescentSelectionError("TPS profile thickness bounds must order min, initial, max")
    return ReviewedTPSResponseProfile(
        profile_id=_required_string(profile, "id", label),
        source_path=str(_TPS_PROFILE_PATH),
        source_digest=_digest_file(path),
        selected_material_id=_required_string(profile, "selected_material_id", label),
        requested_method=_required_string(profile, "requested_method", label),
        allocated_tps_mass_kg=_required_positive_number(profile, "allocated_tps_mass_kg", label),
        allocation_basis=_required_string(profile, "allocation_basis", label),
        protected_area_basis=_required_string(profile, "protected_area_basis", label),
        initial_temperature_k=_required_positive_number(profile, "initial_temperature_k", label),
        initial_thickness_m=initial,
        min_thickness_m=minimum,
        max_thickness_m=maximum,
        temperature_tolerance_k=_required_positive_number(profile, "temperature_tolerance_k", label),
        thickness_tolerance_m=_required_positive_number(profile, "thickness_tolerance_m", label),
        max_iterations=_required_positive_int(profile, "max_iterations", label),
        maturity=_required_string(profile, "maturity", label),
        limitations=_string_tuple(profile, "limitations", label),
    )


def _propulsion_requirement_profile(
    root: Path, selection: EntryDescentRunSelection
) -> ReviewedPropulsionRequirementProfile:
    """Select explicit T7 requirement constraints without candidate-hardware fallback."""

    path = root / _PROPULSION_PROFILE_PATH
    payload = _load_mapping(path, str(_PROPULSION_PROFILE_PATH))
    profiles = payload.get("profiles")
    if not isinstance(profiles, list):
        raise EntryDescentSelectionError(f"{_PROPULSION_PROFILE_PATH}: profiles must be a list")
    matches = [
        item
        for item in profiles
        if isinstance(item, dict)
        and selection.scenario_key in _string_tuple(item, "scenario_keys", str(_PROPULSION_PROFILE_PATH))
        and selection.body_id in _string_tuple(item, "body_ids", str(_PROPULSION_PROFILE_PATH))
    ]
    if len(matches) != 1:
        raise EntryDescentSelectionError(
            "selected scenario/body requires exactly one reviewed propulsion requirement profile"
        )
    profile = matches[0]
    label = str(_PROPULSION_PROFILE_PATH)
    reserve_fraction = _required_probability(profile, "reserve_fraction", label)
    mass_minimum = _required_positive_number(profile, "vehicle_mass_min_kg", label)
    mass_maximum = _required_positive_number(profile, "vehicle_mass_max_kg", label)
    if mass_minimum > mass_maximum:
        raise EntryDescentSelectionError("propulsion requirement profile mass bounds must be ordered")
    return ReviewedPropulsionRequirementProfile(
        profile_id=_required_string(profile, "id", label),
        source_path=str(_PROPULSION_PROFILE_PATH),
        source_digest=_digest_file(path),
        maximum_manoeuvre_duration_s=_required_positive_number(profile, "maximum_manoeuvre_duration_s", label),
        maximum_longitudinal_acceleration_m_s2=_required_positive_number(
            profile, "maximum_longitudinal_acceleration_m_s2", label
        ),
        execution_delta_v_error_m_s=_required_positive_number(profile, "execution_delta_v_error_m_s", label),
        state_knowledge_delta_v_m_s=_required_positive_number(profile, "state_knowledge_delta_v_m_s", label),
        reserve_fraction=reserve_fraction,
        reference_exhaust_velocity_m_s=_required_positive_number(profile, "reference_exhaust_velocity_m_s", label),
        timing_error_s=_required_positive_number(profile, "timing_error_s", label),
        pointing_error_deg=_required_positive_number(profile, "pointing_error_deg", label),
        post_burn_flight_path_angle_error_deg=_required_positive_number(
            profile, "post_burn_flight_path_angle_error_deg", label
        ),
        vehicle_mass_min_kg=mass_minimum,
        vehicle_mass_max_kg=mass_maximum,
        burn_time_resolution_s=_required_positive_number(profile, "burn_time_resolution_s", label),
        valve_transient_duration_s=_required_positive_number(profile, "valve_transient_duration_s", label),
        design_region_grid_count=_required_positive_int(profile, "design_region_grid_count", label),
        entry_state_error_allocations=_entry_state_error_allocations(profile, label),
        pre_burn_covariance_reference=_required_string(profile, "pre_burn_covariance_reference", label),
        manoeuvre_set_reference=_required_string(profile, "manoeuvre_set_reference", label),
        corridor_reference=_required_string(profile, "corridor_reference", label),
        corridor_version=_required_string(profile, "corridor_version", label),
        required_confidence_level=_required_probability(profile, "required_confidence_level", label),
        confidence_method=_required_string(profile, "confidence_method", label),
        reconstruction_deadline_s=_required_positive_number(profile, "reconstruction_deadline_s", label),
        irrevocable_entry_condition=_required_string(profile, "irrevocable_entry_condition", label),
        basis=_required_string(profile, "basis", label),
        maturity=_required_string(profile, "maturity", label),
        limitations=_string_tuple(profile, "limitations", label),
    )


def _entry_state_error_allocations(
    profile: dict[str, Any], label: str
) -> tuple[ReviewedEntryStateErrorAllocation, ...]:
    allocations = profile.get("entry_state_error_allocations")
    if not isinstance(allocations, list) or len(allocations) != 6:
        raise EntryDescentSelectionError(f"{label}: entry_state_error_allocations must contain six mappings")
    expected_sources = {
        "burn_magnitude",
        "burn_timing",
        "burn_pointing",
        "state_vector",
        "vehicle_mass",
        "thruster_transient",
    }
    values: list[ReviewedEntryStateErrorAllocation] = []
    for allocation in allocations:
        if not isinstance(allocation, dict):
            raise EntryDescentSelectionError(f"{label}: entry-state error allocation must be a mapping")
        source = _required_string(allocation, "source", label)
        bounds = _mapping_value(allocation, "allocated_source_bound")
        lower = _optional_number(bounds, "lower", label)
        upper = _optional_number(bounds, "upper", label)
        if lower is None or upper is None or lower > upper:
            raise EntryDescentSelectionError(f"{label}: entry-state error bounds must be ordered numeric values")
        contribution = _mapping_value(allocation, "interface_contribution")
        values.append(
            ReviewedEntryStateErrorAllocation(
                source=source,
                lower=lower,
                upper=upper,
                unit=_required_string(bounds, "unit", label),
                propagation_method=_required_string(allocation, "propagation_method", label),
                epoch_s=_required_nonnegative_number(contribution, "epoch_s", label),
                along_track_m=_required_nonnegative_number(contribution, "along_track_m", label),
                cross_track_m=_required_nonnegative_number(contribution, "cross_track_m", label),
                altitude_m=_required_nonnegative_number(contribution, "altitude_m", label),
                speed_m_s=_required_nonnegative_number(contribution, "speed_m_s", label),
                flight_path_angle_deg=_required_nonnegative_number(
                    contribution, "flight_path_angle_deg", label
                ),
                heading_deg=_required_nonnegative_number(contribution, "heading_deg", label),
                covariance_contribution_basis=_required_string(
                    contribution, "covariance_contribution_basis", label
                ),
                architecture_response=_required_string(allocation, "architecture_response", label),
                verification_method=_required_string(allocation, "verification_method", label),
            )
        )
    if {value.source for value in values} != expected_sources:
        raise EntryDescentSelectionError(f"{label}: entry-state error allocations require the six named sources")
    return tuple(values)


def _selected_deorbit_state(scenario: dict[str, Any], body_id: str) -> dict[str, Any]:
    candidates = [
        _mapping_value(phase, "state")
        for phase in _phase_mappings(scenario)
        if phase.get("kind") == "deorbit_burn"
        and _mapping_value(phase, "state").get("orbital_access_screening", {}).get("body_id") == body_id
    ]
    if len(candidates) != 1:
        raise EntryDescentSelectionError("selected body requires exactly one deorbit-burn state")
    return candidates[0]


def _phase_mappings(scenario: dict[str, Any]) -> list[dict[str, Any]]:
    phases = scenario.get("phases")
    if not isinstance(phases, list):
        raise EntryDescentSelectionError("scenario phases must be a list")
    if not all(isinstance(phase, dict) for phase in phases):
        raise EntryDescentSelectionError("scenario phases must be mappings")
    return phases


def _select_unique[T](options: tuple[T, ...], expected_id: str, kind: str) -> T:
    identifier_field = "product_id" if kind == "launch product" else "package_id"
    matches = [option for option in options if getattr(option, identifier_field) == expected_id]
    if not matches:
        raise EntryDescentSelectionError(f"unknown {kind} ID: {expected_id}")
    if len(matches) != 1:
        raise EntryDescentSelectionError(f"ambiguous {kind} ID: {expected_id}")
    return matches[0]


def _require_applicability(selection: EntryDescentRunSelection, recovery: ReviewedRecoveryPackage) -> None:
    if selection.scenario_key not in recovery.scenario_keys:
        raise EntryDescentSelectionError("recovery package is incompatible with the selected scenario")
    if selection.body_id not in recovery.body_ids:
        raise EntryDescentSelectionError("recovery package is incompatible with the selected body")


def _require_unique_ids[T](items: list[T], field: str, kind: str) -> None:
    values = [getattr(item, field) for item in items]
    duplicates = sorted({value for value in values if values.count(value) > 1})
    if duplicates:
        raise EntryDescentSelectionError(f"ambiguous {kind} IDs: {', '.join(duplicates)}")


def _run_id(selection: EntryDescentRunSelection, digests: tuple[InputDigest, ...]) -> str:
    return (
        "edr-"
        + _canonical_digest(
            {
                "selection": selection.model_dump(mode="json"),
                "model_versions": _MODEL_VERSIONS,
                "dependency_digests": [digest.model_dump(mode="json") for digest in digests],
            }
        )[:24]
    )


def _load_mapping(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise EntryDescentSelectionError(f"required reviewed input is missing: {label}")
    payload = yaml.safe_load(path.read_text())
    if not isinstance(payload, dict):
        raise EntryDescentSelectionError(f"{label} must be a YAML mapping")
    return payload


def _safe_relative_path(root: Path, source_path: str) -> Path:
    path = (root / source_path).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError as error:
        raise EntryDescentSelectionError(f"reviewed source path escapes the repository: {source_path}") from error
    if not path.is_file():
        raise EntryDescentSelectionError(f"required reviewed input is missing: {source_path}")
    return path


def _required_string(payload: dict[str, Any], field: str, label: str) -> str:
    value = payload.get(field)
    if not isinstance(value, str) or not value:
        raise EntryDescentSelectionError(f"{label}: {field} must be a non-empty string")
    return value


def _string_tuple(payload: dict[str, Any], field: str, label: str) -> tuple[str, ...]:
    value = payload.get(field)
    if not isinstance(value, list) or not value or not all(isinstance(item, str) and item for item in value):
        raise EntryDescentSelectionError(f"{label}: {field} must be a non-empty string list")
    return tuple(value)


def _optional_number(payload: dict[str, Any], field: str, label: str) -> float | None:
    value = payload.get(field)
    if value is None:
        return None
    if not isinstance(value, int | float) or isinstance(value, bool):
        raise EntryDescentSelectionError(f"{label}: {field} must be numeric when supplied")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise EntryDescentSelectionError(f"{label}: {field} must be finite when supplied")
    return numeric


def _required_positive_number(payload: dict[str, Any], field: str, label: str) -> float:
    value = _optional_number(payload, field, label)
    if value is None or value <= 0.0:
        raise EntryDescentSelectionError(f"{label}: {field} must be positive")
    return value


def _required_nonnegative_number(payload: dict[str, Any], field: str, label: str) -> float:
    value = _optional_number(payload, field, label)
    if value is None or value < 0.0:
        raise EntryDescentSelectionError(f"{label}: {field} must be non-negative")
    return value


def _required_positive_int(payload: dict[str, Any], field: str, label: str) -> int:
    value = payload.get(field)
    if not isinstance(value, int) or value <= 0:
        raise EntryDescentSelectionError(f"{label}: {field} must be a positive integer")
    return value


def _containment_criterion(payload: dict[str, Any], label: str) -> ReviewedContainmentCriterion:
    criterion = _mapping_value(payload, "containment_criterion")
    required_fraction = _required_probability(criterion, "required_fraction", label)
    confidence_level = _required_probability(criterion, "confidence_level", label)
    return ReviewedContainmentCriterion(
        required_fraction=required_fraction,
        confidence_level=confidence_level,
        confidence_method=_required_string(criterion, "confidence_method", label),
        basis=_required_string(criterion, "basis", label),
    )


def _interface_heading_policy(payload: dict[str, Any], label: str) -> ReviewedInterfaceHeadingPolicy:
    policy = _mapping_value(payload, "interface_heading_policy")
    retained_clearance_fraction = _required_probability(policy, "retained_clearance_fraction", label)
    return ReviewedInterfaceHeadingPolicy(
        retained_clearance_fraction=retained_clearance_fraction,
        convention=_required_string(policy, "convention", label),
        basis=_required_string(policy, "basis", label),
    )


def _entry_angle_sensitivity_plan(
    payload: dict[str, Any], label: str
) -> ReviewedEntryAngleSensitivityPlan:
    raw_widths = payload.get("half_widths_deg")
    if (
        not isinstance(raw_widths, list)
        or len(raw_widths) < 2
        or any(not isinstance(value, int | float) or value <= 0.0 for value in raw_widths)
    ):
        raise EntryDescentSelectionError(
            f"{label}: q2 entry-angle sensitivity requires at least two positive half-widths"
        )
    widths = tuple(float(value) for value in raw_widths)
    if tuple(sorted(widths)) != widths or len(set(widths)) != len(widths):
        raise EntryDescentSelectionError(
            f"{label}: q2 entry-angle sensitivity half-widths must be unique and ascending"
        )
    case_count = _required_positive_int(payload, "case_count_per_population", label)
    if case_count < 3 or case_count % 2 == 0:
        raise EntryDescentSelectionError(
            f"{label}: q2 entry-angle sensitivity case count must be odd and at least three"
        )
    return ReviewedEntryAngleSensitivityPlan(
        half_widths_deg=widths,
        case_count_per_population=case_count,
        basis=_required_string(payload, "basis", label),
        limitations=_string_tuple(payload, "limitations", label),
    )


def _q1_access_atlas_screening(payload: dict[str, Any], label: str) -> dict[str, Any]:
    target_m = _optional_number(payload, "target_perigee_altitude_m", label)
    commitment_m = _optional_number(payload, "maximum_committed_perigee_altitude_m", label)
    if target_m is None or not -100_000.0 <= target_m <= 120_000.0:
        raise EntryDescentSelectionError(
            f"{label}: target_perigee_altitude_m must be between -100000 and 120000"
        )
    if commitment_m is None or not -100_000.0 <= commitment_m <= 120_000.0:
        raise EntryDescentSelectionError(
            f"{label}: maximum_committed_perigee_altitude_m must be between -100000 and 120000"
        )
    if target_m > commitment_m:
        raise EntryDescentSelectionError(
            f"{label}: target perigee must satisfy the atmospheric-commitment threshold"
        )
    return payload


def _required_probability(payload: dict[str, Any], field: str, label: str) -> float:
    value = _optional_number(payload, field, label)
    if value is None or not 0.0 < value <= 1.0:
        raise EntryDescentSelectionError(f"{label}: {field} must be in (0, 1]")
    return value


def _mapping_value(payload: dict[str, Any], field: str) -> dict[str, Any]:
    value = payload.get(field)
    if not isinstance(value, dict):
        raise EntryDescentSelectionError(f"required scenario mapping is missing: {field}")
    return value


def _digest_file(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _canonical_digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
