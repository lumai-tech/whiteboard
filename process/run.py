from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import multiprocessing
import os
import subprocess
import sys
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

import yaml

_PROCESS_DIR = Path(__file__).resolve().parent
if sys.path and Path(sys.path[0]).resolve() == _PROCESS_DIR:
    sys.path.pop(0)
_PROJECT_ROOT = _PROCESS_DIR.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from process.requirements_gen import run_requirements_gen
from process.risk_register import run_risk_register
from process.runtime_mode import USE_SEGMENT_WALKER
from process.solution_space import run_sweep
from process.steps.concept_naming import corridor_records_by_concept
from process.steps.entry_corridor import (
    add_eip_ground_station_contact,
    run_entry_corridor_step,
    write_entry_corridor,
)
from process.steps.hosted_enrichment import run_hosted_tps_enrichment_step
from process.steps.inclination_visibility import run_inclination_visibility_step
from process.steps.launch_vehicle_trade import run_launch_vehicle_trade_step
from process.steps.solution_space_publication import (
    invalidate_solution_space,
    publish_solution_space,
)
from process.steps.state import RunConfiguration, RunInputs, StepStatus
from process.steps.trade_cost import run_trade_cost_step
from process.steps.trade_study_assembly import merge_deorbit_into_trade_study
from process.trade_engine import run_trade_engine
from process.validate import validate_mission
from schema.scenario_model import ScenarioFeature, derive_features

MISSION_YAML_PATH = "MISSION.yaml"
PLATFORM_VERSION = "2.0.0"

# Backward-compatibility alias for tests/modules that still import from process.run.
# Runtime ownership now lives in process/runtime_mode.py.
_USE_SEGMENT_WALKER: bool = USE_SEGMENT_WALKER

# Phase 26 / Plan 26-06 / D-20..D-23 — SSD-backed system improvements.
# Module-level constants surfaced here so they show up under a grep on
# process/run.py (plan verification gate) and so downstream readers can
# trace the SMAD heritage in one location.
_EOL_FACTOR_GAAS: float = 0.78  # SMAD convention, 10^15 e/cm^2 at 550 km / 2 yr
_TPS_FOREBODY_FRACTION: float = 0.60  # heritage blunt-body split (Claude's Discretion #1)
_TPS_BACKSHELL_FRACTION: float = 0.40  # complement of _TPS_FOREBODY_FRACTION
_SYSTEM_CONTINGENCY_FRACTION: float = 0.20  # 20% system mass contingency per D-21
_BUDGETED_TOTAL_MULTIPLIER: float = 1.20  # dry_mass_kg * 1.20  (D-21)

# Phase 19 / SUPPLY-01 — default product bindings per architecture.
# Declared architecture keys map to role → product_tag dicts.
# These are the first-pass representative products; Phase 20 allows per-concept overrides.
_DEFAULT_PRODUCTS_BY_ARCH: dict[str, dict[str, str]] = {
    "stage_ride": {
        "adcs": "adcs_bundle_spin_representative",
        "tps": "pica_family",
    },
    "hosted_cubelab_iod": {
        "adcs": "adcs_bundle_spin_representative",
        "tps": "pica_family",
    },
    "free_flyer_tug": {
        "adcs": "adcs_bundle_3axis_representative",
        "tps": "pica_family",
        "propulsion": "moog_58e_cold_gas",
    },
    "free_flyer_bus": {
        "adcs": "adcs_bundle_3axis_representative",
        "tps": "pica_family",
        "propulsion": "moog_58e_cold_gas",
    },
    "free_flyer_inhouse": {
        "adcs": "adcs_bundle_3axis_representative",
        "tps": "pica_family",
        "propulsion": "moog_58e_cold_gas",
    },
}


DATA_FILES = [
    "data/trajectory_classes.yaml",
    "data/tps_candidates.yaml",
    "data/analogues.yaml",
    "data/interface_data.yaml",
    "data/propulsion_deck.yaml",
    # Phase 7 v2.0 (MDA-05) — new orbital subsystem catalogues
    "data/adcs_components.yaml",
    "data/comms_components.yaml",
    "data/power_modes.yaml",
    # Phase 11 (DATA-01) — MC dispersion sigmas stub (wired in Phase 13)
    "data/uncertainty_models.yaml",
    # Phase 14 (DATA-06) — ground station catalogue for visibility Step 7.6
    "data/ground_stations.yaml",
    # Phase 14 (DATA-07) — launch vehicle catalogue for launch trade Step 7.67
    "data/launch_vehicles.yaml",
    # Phase 20 / HOLISTIC-01..04 — analysis catalogue files
    "data/regulatory/checklist.yaml",
    "data/environments/population.yaml",
    "data/operations/profiles.yaml",
    "data/launch_integration/burden.yaml",
]


def _scenario_features_by_architecture(
    mission_path: str | Path = "MISSION.yaml",
) -> dict[str, frozenset[ScenarioFeature]]:
    """Project declared scenario services onto the temporary legacy key.

    The batch runner still indexes its compatibility results by legacy architecture
    value. Recognition policy must nevertheless come from the compiled scenario,
    not from an architecture-name convention.
    """
    from process.platform.scenario_compiler import compile_legacy_scenarios

    features: dict[str, frozenset[ScenarioFeature]] = {}
    for scenario in compile_legacy_scenarios(mission_path):
        features.setdefault(
            scenario.legacy_architecture,
            derive_features(scenario.resolved.definition),
        )
    return features


@dataclasses.dataclass(frozen=True)
class _BatchScenarioRoutes:
    legacy_adapters: dict[str, Any]
    native_scenarios: dict[str, Any]

    @property
    def native_only_architectures(self) -> frozenset[str]:
        return frozenset(self.native_scenarios)


def _canonical_batch_scenarios(
    mission: Any,
    *,
    mission_path: str | Path = "MISSION.yaml",
    requested_name: str | None = None,
) -> list[Any]:
    """Build normal batch jobs from declared active scenario defaults.

    Normal batch result keys and command-line selection use only active scenario
    concepts. The resolved scenario carries the source MissionConcept explicitly,
    so batch-default expansion does not consult the legacy selection projection.
    Non-default configurations remain available through the platform API rather
    than consuming every routine batch run.
    """
    from process.platform.scenario_compiler import compile_legacy_scenarios

    scenarios: list[Any] = []
    for compiled in compile_legacy_scenarios(mission_path):
        instance = compiled.resolved.instance
        if not instance.batch_default:
            continue
        name = instance.active_concept
        if requested_name is not None and requested_name != name:
            continue
        mission_concept = instance.mission_concept
        concept = next(
            (
                item
                for item in mission.missions
                if item.name == mission_concept
            ),
            None,
        )
        if concept is None:
            raise ValueError(
                f"scenario {instance.key.slug!r}/{instance.key.configuration!r} "
                "does not declare a valid mission_concept"
            )
        concept = concept.model_copy(update={"name": name})
        scenarios.append(concept)
    if not scenarios:
        available = [
            item.resolved.instance.active_concept
            for item in compile_legacy_scenarios(mission_path)
            if item.resolved.instance.batch_default
        ]
        raise ValueError(
            f"no active batch scenario matched {requested_name!r}; available: {available}"
        )
    return scenarios


def _batch_scenario_routes(
    mission_path: str | Path = "MISSION.yaml",
) -> _BatchScenarioRoutes:
    """Classify strict legacy projections without lossy graph conversion."""
    from process.platform.scenario_compiler import compile_legacy_scenarios
    from process.platform.scenario_graph import LegacySegmentWalkerAdapter

    legacy_adapters: dict[str, Any] = {}
    native_scenarios: dict[str, Any] = {}
    for scenario in compile_legacy_scenarios(mission_path):
        if (
            scenario.legacy_architecture in legacy_adapters
            or scenario.legacy_architecture in native_scenarios
        ):
            continue
        try:
            legacy_adapters[scenario.legacy_architecture] = (
                LegacySegmentWalkerAdapter.from_resolved(scenario.resolved)
            )
        except ValueError:
            native_scenarios[scenario.legacy_architecture] = scenario.resolved
    return _BatchScenarioRoutes(legacy_adapters, native_scenarios)


def _execute_native_batch_scenario(
    resolved_scenario: Any,
    concept: Any,
    registry: Any,
) -> Any:
    """Route a recognised graph through its batch handler once."""
    from process.native_batch import (  # noqa: PLC0415
        BusCapsuleBatchGraphPhaseHandler,
        IntegratedReturnVehicleBatchGraphPhaseHandler,
        execute_bus_capsule_native_batch,
        execute_integrated_return_native_batch,
    )
    from process.platform.scenario_graph import ScenarioGraph  # noqa: PLC0415

    definition = resolved_scenario.definition
    graph = ScenarioGraph.from_definition(definition)
    services = _native_batch_services(concept, registry)
    if BusCapsuleBatchGraphPhaseHandler.supports(definition):
        return execute_bus_capsule_native_batch(graph, services).mission_results
    if IntegratedReturnVehicleBatchGraphPhaseHandler.supports(definition):
        return execute_integrated_return_native_batch(graph, services).mission_results
    raise ValueError("no native batch handler is registered for this scenario")


# ─────────────────────────────────────────────────────────────────────────────
# Phase 18 / ARCH-01 — Segment walker helpers
# ─────────────────────────────────────────────────────────────────────────────

def _mission_results_to_legacy_dict(
    mr: "Any",
    elapsed_s: float,
) -> dict[str, Any]:
    """Translate v4 MissionResults -> flat dict shape that legacy code expects.

    Phase 18 / Decision 1 — this adapter is called only on the
    _USE_SEGMENT_WALKER=True branch. It populates the same keys that
    process/run.py used to write into results[scenario.name] from a
    DesignPoint. .get() fallbacks guard against partial segment results
    during development (e.g. a NaturalDecay-only architecture has no entry
    segment to read total_mass_kg from).
    """
    from core.data import Data  # noqa: PLC0415

    entry_seg: Data | None = (
        mr.segments.get("entry")
        or mr.segments.get("stage_disposal_ride")
    )
    on_orbit_seg: Data | None = mr.segments.get("on_orbit")

    def _seg_get(seg: "Data | None", key: str, default: Any) -> Any:
        if seg is None:
            return default
        return seg.get(key, default)

    return {
        "converged": _seg_get(entry_seg, "converged", True),
        "feasible": mr.physics_feasible,
        "convergence_iterations": _seg_get(entry_seg, "convergence_iterations", 0),
        "final_delta": _seg_get(entry_seg, "final_delta", 0.0),
        "constraint_violated": _seg_get(entry_seg, "constraint_violated", None),
        "total_mass_kg": _seg_get(entry_seg, "total_mass_kg", 0.0),
        "tps_mass_kg": _seg_get(entry_seg, "tps_mass_kg", 0.0),
        "peak_decel_g": _seg_get(entry_seg, "peak_decel_g", 0.0),
        "peak_heating_rate_W_m2": _seg_get(entry_seg, "peak_heating_rate_W_m2", 0.0),  # noqa: N806
        "ballistic_coeff_kg_m2": _seg_get(entry_seg, "ballistic_coeff_kg_m2", 0.0),
        "subsystem_mass_kg": _seg_get(on_orbit_seg, "subsystem_mass_kg", 0.0),
        "orbital_converged": _seg_get(on_orbit_seg, "orbital_converged", True),
        "power_margin_fraction": _seg_get(on_orbit_seg, "power_margin_fraction", 1.0),
        "elapsed_s": elapsed_s,
    }


def _build_vehicle_from_concept(concept: "Any") -> "Any":
    """Phase 18/19 v4 Vehicle construction from validated MissionConcept.

    Preference chain (CONTEXT.md Decision 2):
      vehicle.* fields take precedence over flat MissionConcept fields.
      Both coexist until Phase 23.

    Phase 19 / SUPPLY-01: binds default Products from data/catalogue via
    _DEFAULT_PRODUCTS_BY_ARCH so downstream analysis can read typed Component
    properties without a separate registry lookup.
    """
    from core.vehicle import Geometry, Payload, Vehicle  # noqa: PLC0415

    if getattr(concept, "vehicle", None) is not None:
        v = concept.vehicle
        diameter_m = float(v.diameter_m)
        length_m = float(v.length_m)
        cd = float(v.Cd)
        payload_mass_kg = float(v.payload.mass_kg)
        payload_volume_m3 = float(v.payload.volume_m3)
        biology_min_duration_days = float(v.payload.biology_min_duration_days)
        temperature_limits_K = tuple(float(x) for x in v.payload.temperature_limits_K)
    else:
        diameter_m = float(concept.diameter_m)
        length_m = float(concept.height_m) * 0.6  # heuristic: flat fields lack length_m
        cd = float(concept.cd)
        payload_mass_kg = float(concept.payload_mass_kg)
        payload_volume_m3 = 0.002
        biology_min_duration_days = 5.0  # Phase 18 default for legacy concepts
        temperature_limits_K = (274.0, 310.0)

    vehicle: "Any" = Vehicle(
        tag=concept.name,
        geometry=Geometry(diameter_m=diameter_m, length_m=length_m, Cd=cd),
        payload=Payload(
            mass_kg=payload_mass_kg,
            volume_m3=payload_volume_m3,
            biology_min_duration_days=biology_min_duration_days,
            temperature_limits_K=temperature_limits_K,  # type: ignore[arg-type]
        ),
    )

    # SUPPLY-01: bind default products from catalogue for this architecture.
    arch_val = str(getattr(concept, "architecture", "") or "")
    if arch_val is not None and arch_val in _DEFAULT_PRODUCTS_BY_ARCH:
        from pathlib import Path as _Path  # noqa: PLC0415

        from components.base import Component  # noqa: PLC0415
        from supply.registry import SupplyRegistry  # noqa: PLC0415
        _cat_dir = _Path("data/catalogue")
        if _cat_dir.exists():
            _reg = SupplyRegistry(_cat_dir)
            for role, product_tag in _DEFAULT_PRODUCTS_BY_ARCH[arch_val].items():
                try:
                    product = _reg.product(product_tag)
                    component = Component.from_product(role, product)
                    vehicle = vehicle.with_component(role, component)
                except KeyError:
                    pass  # catalogue tag not yet present — silently skip

    return vehicle


def _build_phase18_analyses() -> "Any":
    """Phase 18 AnalysisSet — holistic fields are stub instances per Decision 4."""
    from analyses.base import AnalysisSet  # noqa: PLC0415
    from analyses.stubs import (  # noqa: PLC0415
        InsuranceAnalysisStub,
        LaunchIntegrationAnalysisStub,
        OperationsAnalysisStub,
        RegulatoryAnalysisStub,
    )

    return AnalysisSet(
        trajectory=object(), thermal=object(), mass=object(), orbital=object(),
        power=object(), comms=object(), deorbit=object(), cost=object(),
        regulatory=RegulatoryAnalysisStub(),
        insurance=InsuranceAnalysisStub(),
        operations=OperationsAnalysisStub(),
        launch_integration=LaunchIntegrationAnalysisStub(),
    )


def _build_phase20_analyses() -> "Any":
    """Phase 20 AnalysisSet — holistic fields are real catalogue-backed instances (EXPORT-02..05)."""
    from analyses.base import AnalysisSet  # noqa: PLC0415
    from analyses.insurance.liability import InsuranceAnalysis  # noqa: PLC0415
    from analyses.launch_integration import LaunchIntegrationAnalysis  # noqa: PLC0415
    from analyses.regulatory import RegulatoryAnalysis  # noqa: PLC0415
    from analyses.operations import OperationsAnalysis  # noqa: PLC0415

    return AnalysisSet(
        trajectory=object(), thermal=object(), mass=object(), orbital=object(),
        power=object(), comms=object(), deorbit=object(), cost=object(),
        regulatory=RegulatoryAnalysis(),
        insurance=InsuranceAnalysis(),
        operations=OperationsAnalysis(),
        launch_integration=LaunchIntegrationAnalysis(),
    )


def _native_batch_services(concept: "Any", registry: "Any") -> "Any":
    """Capture established batch construction for a future native graph handler."""
    from process.mda import MDA  # noqa: PLC0415
    from process.native_batch import NativeBatchExecutionServices  # noqa: PLC0415

    return NativeBatchExecutionServices(
        concept=concept,
        registry=registry,
        build_vehicle=_build_vehicle_from_concept,
        build_mission=_build_mission_for_concept,
        build_analyses=_build_phase20_analyses,
        run_mda=lambda analyses, vehicle, mission, supply: MDA(analyses).run(
            vehicle, mission, registry=supply
        ),
    )


def _build_mission_for_concept(concept: "Any") -> "Any":
    """Phase 18 architecture-factory dispatch table."""
    from missions.architectures import (  # noqa: PLC0415
        free_flyer_bus, free_flyer_inhouse, free_flyer_tug,
        hosted_cubelab_iod, stage_ride,
    )

    assert concept.architecture is not None, "validate.py guarantees non-None architecture"
    table: dict[str, Any] = {
        "hosted_cubelab_iod": hosted_cubelab_iod.build,
        "stage_ride": stage_ride.build,
        "free_flyer_tug": free_flyer_tug.build,
        "free_flyer_bus": free_flyer_bus.build,
        "free_flyer_inhouse": free_flyer_inhouse.build,
    }
    factory = table[concept.architecture]
    return factory(concept)


# ─────────────────────────────────────────────────────────────────────────────

def _sha256_file(path: str) -> str:
    """SHA-256 hash of file contents (not mtime) for stale-data detection."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_hash() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def _load_data() -> dict[str, Any]:
    """Load and index all data/ seed files."""
    traj_classes: dict[str, Any] = {
        tc["name"]: tc
        for tc in yaml.safe_load(Path("data/trajectory_classes.yaml").read_text())["trajectory_classes"]
    }
    tps_cands: dict[str, Any] = {
        tc["name"]: tc
        for tc in yaml.safe_load(Path("data/tps_candidates.yaml").read_text())["tps_candidates"]
    }
    # Validate required TPS field names are present
    required_tps_fields = [
        "density_kg_m3", "k_W_mK", "cp_J_kgK", "H_abl_J_kg",
        "emissivity", "surface_T_K", "min_gauge_m", "bondline_m",
    ]
    for name, cand in tps_cands.items():
        missing = [f for f in required_tps_fields if f not in cand]
        if missing:
            raise ValueError(
                f"data/tps_candidates.yaml: candidate '{name}' missing fields: {missing}"
            )
    # Phase 7 v2.0 (MDA-05): load new orbital subsystem catalogues
    adcs_catalogue: list[dict[str, Any]] = yaml.safe_load(
        Path("data/adcs_components.yaml").read_text()
    )["adcs_components"]
    comms_catalogue: list[dict[str, Any]] = yaml.safe_load(
        Path("data/comms_components.yaml").read_text()
    )["comms_components"]
    power_modes: list[dict[str, Any]] = yaml.safe_load(
        Path("data/power_modes.yaml").read_text()
    )["power_modes"]

    return {
        "trajectory_classes": traj_classes,
        "tps_candidates": tps_cands,
        "adcs_catalogue": adcs_catalogue,
        "comms_catalogue": comms_catalogue,
        "power_modes": power_modes,
    }


def _load_uncertainty_model(mission: Any, concept: str | None = None) -> Any:
    """Load UncertaintyModel merging YAML defaults with programme-level and (optionally)
    concept-level MISSION.yaml overrides — 3-level priority chain (Phase 17 / D-03).

    Source: data/uncertainty_models.yaml `uncertainty_models.default` table (DATA-07).

    Priority (lowest -> highest):
        yaml_defaults  <  programme uncertainty_model  <  concept overrides

    Args:
        mission: validated MissionModel instance.
        concept: optional concept name; when provided AND
            ``mission.uncertainty_model_overrides`` has that key, those sigmas win.
            ``mc_seed`` is intentionally NOT overridable per-concept — reproducibility
            requires it programme-global only. ``UncertaintyModelSchema`` excludes
            mc_seed; this function additionally strips it from concept overrides as a
            defensive guard against direct dict-style YAML.

    Backward compatibility: when ``concept is None`` the function returns a result
    byte-identical to the pre-Phase-17 2-level merge — existing call sites work
    unchanged.
    """
    from analyses.types import UncertaintyModel as UncertaintyModelDC  # noqa: PLC0415

    defaults_path = Path("data/uncertainty_models.yaml")
    defaults: dict[str, Any] = {}
    if defaults_path.exists():
        yaml_root = yaml.safe_load(defaults_path.read_text()) or {}
        defaults = (yaml_root.get("uncertainty_models") or {}).get("default", {}) or {}

    mission_um = getattr(mission, "uncertainty_model", None)
    overrides: dict[str, Any] = {}
    if mission_um is not None:
        # Pydantic v2 model_dump
        overrides = {k: v for k, v in mission_um.model_dump().items() if v is not None}

    # Phase 17: concept-level overrides (third priority, highest)
    concept_overrides: dict[str, Any] = {}
    if concept is not None:
        all_overrides = getattr(mission, "uncertainty_model_overrides", None)
        if all_overrides is not None:
            # Pydantic v2 with extra='allow' surfaces concept keys via __pydantic_extra__
            extras = getattr(all_overrides, "__pydantic_extra__", None) or {}
            concept_block = extras.get(concept)
            if concept_block is None:
                # Fallback to attribute access (handles edge case of declared fields)
                concept_block = getattr(all_overrides, concept, None)
            if concept_block is not None:
                if hasattr(concept_block, "model_dump"):
                    concept_overrides = {
                        k: v for k, v in concept_block.model_dump().items() if v is not None
                    }
                elif isinstance(concept_block, dict):
                    concept_overrides = {k: v for k, v in concept_block.items() if v is not None}
                # Defensive: mc_seed is programme-global only (D-03 — not overridable per-concept)
                concept_overrides.pop("mc_seed", None)

    merged = {**defaults, **overrides, **concept_overrides}  # concept wins
    # Filter to only fields the dataclass knows about
    valid_fields = {f.name for f in dataclasses.fields(UncertaintyModelDC)}
    kwargs = {k: v for k, v in merged.items() if k in valid_fields}
    return UncertaintyModelDC(**kwargs)


def _extract_nominal_mc_inputs(mission: Any, data: dict[str, Any]) -> Any | None:
    """Read trade_study.json ranked_points[0], assemble MCNominalInputs from
    scenario + trajectory_class. Returns None if no feasible nominal exists.

    Per RESEARCH.md Pitfall 3: trade_study.json ranked_points lack fpa_deg and
    velocity_ms. These come from MISSION.yaml scenario + trajectory_classes.yaml.
    """
    from process.monte_carlo import MCNominalInputs  # noqa: PLC0415

    ts_path = Path("outputs/trade_study.json")
    if not ts_path.exists():
        return None
    try:
        ts = json.loads(ts_path.read_text())
    except json.JSONDecodeError:
        return None
    ranked = ts.get("ranked_points", [])
    if not ranked:
        return None
    # rank=1 first; if no feasible row, return None
    top1 = sorted(ranked, key=lambda r: int(r.get("rank", 9999)))[0]
    if not top1.get("feasible", False):
        return None
    scenario_name = top1.get("scenario")
    scenario = next((s for s in mission.missions if s.name == scenario_name), None)
    if scenario is None:
        return None
    traj_class_name = scenario.trajectory_class
    traj_class = data["trajectory_classes"].get(traj_class_name, {})
    nominal_fpa_deg = float(traj_class.get("nominal_efpa_deg", -1.8))
    nominal_vel_kms = float(traj_class.get("entry_velocity_kms", 7.8))
    return MCNominalInputs(
        mass_kg=float(scenario.entry_mass_kg),
        diameter_m=float(scenario.diameter_m),
        cd=float(scenario.cd),
        fpa_deg=nominal_fpa_deg,
        velocity_ms=nominal_vel_kms * 1000.0,
        altitude_km=120.0,  # standard EIP altitude (matches deorbit step)
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="LAP analysis runner")
    parser.add_argument("--dry-run", action="store_true", help="Validate only, no execution")
    parser.add_argument("--scenario", type=str, default=None, help="Run specific scenario only")
    parser.add_argument(
        "--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1),
        help="Worker count for parallel sweep (default: cpu_count - 1)",
    )
    args = parser.parse_args()

    # Step 1: validate (always, including --dry-run)
    mission = validate_mission(MISSION_YAML_PATH)
    scenario_features_by_architecture = _scenario_features_by_architecture(MISSION_YAML_PATH)
    batch_scenario_routes = _batch_scenario_routes(MISSION_YAML_PATH)

    if args.dry_run:
        print("MISSION.yaml validation passed (--dry-run). No execution.")
        sys.exit(0)

    # Set spawn start method for macOS/Streamlit compatibility (STATE.md constraint)
    # Must be set here (not inside run_sweep) — only the main entry point may call set_start_method
    try:
        multiprocessing.set_start_method("spawn")
    except RuntimeError:
        pass  # already set

    # Step 2: load data
    data = _load_data()

    # Step 3: build methods dispatch dict
    methods: dict[str, Any] = {
        "trajectory": {"entry_integrator": mission.methods.trajectory.entry_integrator},
        "thermal": {
            "heating_relation": mission.methods.thermal.heating_relation,
            "tps_sizing_method": mission.methods.thermal.tps_sizing_method,
        },
        "mass": {
            "structural_method": mission.methods.mass.structural_method,
            "recovery_method": mission.methods.mass.recovery_method,
            "closure_method": mission.methods.mass.closure_method,
        },
    }

    try:
        scenarios_to_run = _canonical_batch_scenarios(
            mission,
            mission_path=MISSION_YAML_PATH,
            requested_name=args.scenario,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    if not _USE_SEGMENT_WALKER:
        print(
            "[runtime_mode] legacy dual-loop fallback has been retired; "
            "segment-walker is the only supported run path."
        )
        raise SystemExit(2)

    os.makedirs("outputs", exist_ok=True)

    results: dict[str, Any] = {}
    module_status: dict[str, str] = {}
    mr_by_arch: dict[str, Any] = {}  # Phase 20 / EXPORT-04: MissionResults keyed by architecture tag

    # constraints_dict is constant across all scenarios — hoist before the loop so
    # post-loop steps (corridor, deorbit) can reference it regardless of which branch ran.
    constraints_dict = mission.constraints.model_dump() if mission.constraints else {}

    # Nominal EIP FPA is constant across all scenarios (from mission.shared).
    # Hoisted before the loop so post-loop steps can reference it without relying
    # on the last iteration's assignment.
    nominal_eip_fpa_deg: float = float(
        getattr(mission.shared, "eip_fpa_deg", None) or -1.8
    )

    # Phase 19 / CO-01: construct SupplyRegistry once for the entire run.
    from pathlib import Path as _PathRun  # noqa: PLC0415

    from supply.registry import SupplyRegistry as _SupplyRegistry  # noqa: PLC0415
    _catalogue_dir = _PathRun("data/catalogue")
    registry = _SupplyRegistry(_catalogue_dir) if _catalogue_dir.exists() else None
    run_inputs = RunInputs(
        mission=mission,
        data=data,
        methods=methods,
        registry=registry,
        configuration=RunConfiguration(workers=args.workers, scenario=args.scenario),
    )
    status = StepStatus(module_status)

    for scenario in scenarios_to_run:
        # CO-03: inject mission-level shared params so factories can read orbit_alt_km
        # and inclination_deg from concept.shared (concept.shared defaults to 550/97.5;
        # overwrite with the actual MissionModel.shared before calling factories).
        scenario.shared = mission.shared

        scenario_dict = scenario.model_dump()
        # Resolve SweepParam to scalar for MDA run
        shared = mission.shared
        orbit_alt = shared.orbit_alt_km
        if hasattr(orbit_alt, "value"):
            scenario_dict["orbit_alt_km"] = orbit_alt.value
        else:
            scenario_dict["orbit_alt_km"] = float(orbit_alt)

        # Phase 18 / ARCH-01 — segment walker path (legacy fallback retired).
        from process.mda import MDA  # noqa: PLC0415
        t0 = time.perf_counter()
        try:
            _arch_val = str(getattr(scenario, "architecture", "") or "")
            adapter = batch_scenario_routes.legacy_adapters.get(_arch_val)
            if adapter is not None:
                vehicle = _build_vehicle_from_concept(scenario)
                mission_obj = _build_mission_for_concept(scenario)
                analyses = _build_phase20_analyses()
                mr = adapter.execute(
                    lambda: MDA(analyses).run(vehicle, mission_obj, registry=registry)
                )
                execution_path = "segment walker"
            else:
                native_scenario = batch_scenario_routes.native_scenarios.get(_arch_val)
                if native_scenario is None:
                    raise ValueError(f"no batch route is registered for {_arch_val!r}")
                mr = _execute_native_batch_scenario(native_scenario, scenario, registry)
                execution_path = "native graph"
            elapsed = time.perf_counter() - t0
            module_status[scenario.name] = "pass" if mr.physics_feasible else "fail"
            results[scenario.name] = _mission_results_to_legacy_dict(mr, elapsed)
            if _arch_val is not None:
                mr_by_arch[_arch_val] = mr
            print(
                f"[{scenario.name}] ({execution_path}) "
                f"feasible={mr.physics_feasible} t={elapsed:.3f}s"
            )
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            module_status[scenario.name] = "error"
            results[scenario.name] = {"error": str(exc), "elapsed_s": elapsed}
            print(f"[{scenario.name}] (segment walker) ERROR: {exc}")

    # Phase 19 / SUPPLY-02: optional ProductSelector trade table for adcs_reaction_wheel.
    # Runs only when the catalogue contains ≥ 1 adcs_reaction_wheel candidate.
    print("\n--- Product Selector Trade (ADCS Reaction Wheel) ---")
    if registry is not None:
        try:
            reaction_wheel_candidates = registry.candidates("adcs_reaction_wheel")
            if reaction_wheel_candidates and scenarios_to_run:
                from process.mda import MDA as _MDA  # noqa: PLC0415
                from supply.selector import ProductSelector  # noqa: PLC0415
                baseline_concept = scenarios_to_run[0]
                baseline_vehicle = _build_vehicle_from_concept(baseline_concept)
                baseline_mission = _build_mission_for_concept(baseline_concept)
                baseline_analyses = _build_phase20_analyses()
                selector = ProductSelector()
                trade_rows = selector.trade(
                    vehicle=baseline_vehicle,
                    mission=baseline_mission,
                    component_role="adcs",
                    candidates=reaction_wheel_candidates,
                    mda=_MDA(baseline_analyses),
                    registry=registry,
                )
                trade_payload = [
                    {
                        "product_tag": r.product_tag,
                        "supplier_tag": r.supplier_tag,
                        "physics_feasible": r.physics_feasible,
                        "total_mission_mass_kg": r.total_mission_mass_kg,
                        "candidate_mass_kg": r.candidate_mass_kg,
                        "cost_gbp": r.cost_gbp,
                        "lead_time_weeks": r.lead_time_weeks,
                        "trl": r.trl,
                        "export_classification": r.export_classification,
                        "notes": r.notes,
                    }
                    for r in trade_rows
                ]
                Path("outputs/product_trade_adcs_reaction_wheel.json").write_text(
                    json.dumps(trade_payload, indent=2, sort_keys=True) + "\n"
                )
                module_status["product_trade_adcs"] = "pass"
                print(f"[product_trade_adcs] {len(trade_rows)} candidates ranked")
            else:
                module_status["product_trade_adcs"] = "skipped"
                print("[product_trade_adcs] skipped: no adcs_reaction_wheel products in catalogue")
        except Exception as exc:
            print(f"Product trade error: {exc}")
            module_status["product_trade_adcs"] = "error"
    else:
        module_status["product_trade_adcs"] = "skipped"
        print("[product_trade_adcs] skipped: no registry")

    # Step 5: Solution space sweep
    print("\n--- Solution Space Sweep ---")
    # TD-055: a new chain must not leave its predecessor's evidence available if
    # a later producer fails before the single publication step.
    invalidate_solution_space()
    try:
        df_sweep = run_sweep(
            run_inputs.mission,
            cast(dict[str, Any], run_inputs.data),
            cast(dict[str, Any], run_inputs.methods),
            workers=run_inputs.configuration.workers,
        )
        module_status["solution_space"] = "pass"
    except SystemExit as exc:
        print(f"Solution space aborted: {exc}")
        module_status["solution_space"] = "aborted"
        df_sweep = None

    # Step 6 (the trade engine) used to run here, immediately after the sweep.
    # It now runs after the corridor and the hosted TPS enrichment, so it ranks
    # sized rows rather than unsized ones — see the chain comment at Step 7.05.
    # Nothing between here and there consumes `trade_study.json`.

    # Step 6.5: De-orbit ΔV (DEORBIT-01 / D-06)
    print("\n--- De-orbit ΔV Budget ---")
    deorbit_results: dict[str, Any] = {}
    try:
        from analyses.astrodynamics.deorbit import compute_deorbit_budget  # noqa: PLC0415  # local import keeps module load lazy

        # Resolve shared orbit altitude (handles SweepParam vs scalar) — mirror pattern at lines 197–202
        shared_for_deorbit = mission.shared
        orbit_alt_for_deorbit = shared_for_deorbit.orbit_alt_km
        if hasattr(orbit_alt_for_deorbit, "value"):
            orbit_alt_km_value = float(orbit_alt_for_deorbit.value)
        else:
            orbit_alt_km_value = float(orbit_alt_for_deorbit)

        # Per CONTEXT.md D-10 + RESEARCH.md A1: inclination_change_deg is the PLANE-CHANGE DELTA,
        # NOT the absolute orbit inclination. Lumai Gen-1 has no planned plane change → 0.0.
        inclination_change_deg = 0.0

        # Phase 14 gap B: resolve absolute inclination + landing latitude for the
        # atmosphere-relative EIP velocity correction.  shared.inclination_deg is the
        # ABSOLUTE orbit inclination (NOT inclination_change_deg, which is the plane-change delta).
        incl_abs_deg = float(
            shared_for_deorbit.inclination_deg
            if shared_for_deorbit.inclination_deg is not None
            else 97.5
        )
        _recovery_for_deorbit = (
            mission.recovery_zone if hasattr(mission, "recovery_zone") else {}
        )
        if hasattr(_recovery_for_deorbit, "model_dump"):
            _recovery_for_deorbit = _recovery_for_deorbit.model_dump()
        elif not isinstance(_recovery_for_deorbit, dict):
            _recovery_for_deorbit = {
                "centre_lat_deg": getattr(_recovery_for_deorbit, "centre_lat_deg", 0.0),
                "centre_lon_deg": getattr(_recovery_for_deorbit, "centre_lon_deg", 0.0),
            }
        landing_lat_deg = float(_recovery_for_deorbit.get("centre_lat_deg", 0.0))

        for scenario in scenarios_to_run:
            # D-14: Use propulsion_type from subsystems config, not scenario name.
            # If propulsion_type is "none" or absent → passive deorbit, isp_s=None.
            # All other scenarios (e.g. cold_gas) use representative Isp = 220.0 s.
            scenario_isp_s: float | None = None
            propulsion = (
                getattr(scenario.subsystems, "propulsion_type", None) or ""
            )
            if propulsion.lower() not in ("none", ""):
                scenario_isp_s = 220.0

            dr = compute_deorbit_budget(
                orbit_alt_km=orbit_alt_km_value,
                inclination_change_deg=inclination_change_deg,
                eip_alt_km=120.0,    # standard EIP altitude per RESEARCH.md
                eip_fpa_deg=nominal_eip_fpa_deg,
                mass_kg=float(scenario.entry_mass_kg),
                isp_s=scenario_isp_s,
                incl_deg=incl_abs_deg,            # Phase 14 gap B
                landing_lat_deg=landing_lat_deg,  # Phase 14 gap B
            )
            deorbit_results[scenario.name] = dataclasses.asdict(dr)
            print(
                f"[deorbit/{scenario.name}] dv_total={dr.delta_v_total_ms:.1f} m/s "
                f"prop={dr.propellant_mass_kg:.3f} kg "
                f"eip_v={dr.eip_velocity_ms:.0f} m/s"
            )
            if dr.eip_velocity_relative_ms > 0:
                print(
                    f"[deorbit/{scenario.name}] eip_v_rel={dr.eip_velocity_relative_ms:.0f} m/s "
                    f"(delta vs inertial = {dr.eip_velocity_relative_ms - dr.eip_velocity_ms:+.0f} m/s)"
                )

        # The `trade_study.json` write that used to live here has moved to the
        # explicit assembly step after the trade engine (D-06 is unchanged; only
        # where the key is written moved).
        #
        # This step computes `deorbit_results` from the mission and nothing else —
        # it never needed the trade study. Merging into that file here is a
        # detachable side effect, and it was the only reason the trade engine had
        # to run *before* the corridor: the file had to exist for deorbit to
        # append to. That forced order is what made the HARLEM sizing unfixable in
        # place (TD-054), because the corridor could not precede the sweep.
        #
        # `deorbit_results` is now a value passed to its consumers — the corridor
        # step already took it that way — and the assembly step owns the write.
        module_status["deorbit"] = "pass"
    except Exception as exc:
        print(f"Deorbit error: {exc}")
        module_status["deorbit"] = "error"

    # Step 7: producer of the explicit entry-corridor artefact.  Its one file
    # write follows the EIP-contact augmentation below, after the artefact is complete.
    entry_corridor = run_entry_corridor_step(
        scenarios_to_run,
        constraints_dict,
        deorbit_results,
        nominal_eip_fpa_deg,
        status,
    )

    # ------------------------------------------------------------------
    # The reordered sweep -> corridor -> trade chain (ADR-0006).
    #
    # Was:  sweep -> trade engine -> deorbit (writes trade_study.json) -> corridor
    # Now:  sweep -> deorbit -> corridor -> hosted TPS enrichment
    #                -> trade engine -> trade-study assembly
    #
    # The old order was not driven by a computational dependency. `run_trade_engine`
    # reads only `solution_space.parquet`; the deorbit step computed independently
    # and merely appended its results to `trade_study.json`, which the trade engine
    # had to have created first. That side effect pinned the trade engine ahead of
    # the corridor, and therefore pinned the corridor behind the sweep — which is
    # why ANALYSIS-SPEC §3.3-3.6 could not be satisfied in place (TD-054): the sweep
    # needs corridor heat loads that did not exist yet.
    #
    # Detaching the write breaks the knot. The corridor now precedes the trade
    # engine, the hosted rows get sized from a same-run artefact instead of a
    # previous run's file, and the trade engine ranks the sized rows.
    # ------------------------------------------------------------------

    # Step 7.05: hosted TPS sizing — the HARLEM fields the sweep could not compute.
    df_sweep = run_hosted_tps_enrichment_step(
        df_sweep,
        mission,
        scenarios_to_run,
        entry_corridor,
        status,
    )

    # Step 6 (moved): Trade engine, now over the enriched frame. The feasibility
    # gate tests the post-enrichment frame, so a row the sizing rules out cannot be
    # ranked and a row it rules in is not skipped.
    #
    # The frame is passed in and the scored frame taken back out (TD-055). The
    # engine used to read `solution_space.parquet` and write `maut_score` back to
    # it, which made the parquet a channel between steps rather than an output.
    if df_sweep is not None and df_sweep["feasible"].any():
        print("\n--- Trade Engine ---")
        try:
            trade_result = run_trade_engine(mission, df_sweep)
            df_sweep = trade_result.solution_space
            module_status["trade_engine"] = "pass"
        except Exception as exc:
            print(f"Trade engine error: {exc}")
            module_status["trade_engine"] = "error"
            # A published solution space is completed evidence.  Continuing
            # would publish an unscored frame after the ranking producer failed.
            raise
    else:
        module_status["trade_engine"] = "skipped"
        print("Trade engine skipped: no feasible design points or sweep failed")

    # Step 6.1: explicit trade-study assembly — merge the deorbit artefact into
    # trade_study.json now that the trade engine has created it (D-06).
    merge_deorbit_into_trade_study(deorbit_results, status)

    # Step 7.5: Monte Carlo performance (MC-01 through MC-04 / Phase 13 / D-05)
    # MC_SHOTS env var allows make run-fast to override the 500-shot default for UI iteration.
    # `make run` (default 500) is the verify-repro contract — never override outside dev.
    print("\n--- Monte Carlo Performance ---")
    try:
        from process.monte_carlo import run_monte_carlo  # noqa: PLC0415

        n_shots = int(os.environ.get("MC_SHOTS", 500))
        uncertainty = _load_uncertainty_model(mission)
        nominal = _extract_nominal_mc_inputs(mission, data)
        if nominal is None:
            print("Monte Carlo skipped: no feasible nominal design")
            module_status["monte_carlo"] = "skipped"
        else:
            run_monte_carlo(
                nominal=nominal,
                uncertainty=uncertainty,
                n_shots=n_shots,
                seed=uncertainty.mc_seed,
                workers=args.workers,
                output_path="outputs/monte_carlo.parquet",
            )
            module_status["monte_carlo"] = "pass"
    except Exception as exc:
        print(f"Monte Carlo error: {exc}")
        module_status["monte_carlo"] = "error"

    # Step 7.6: Ground station visibility (VIS-01 / Phase 14)
    print("\n--- Ground Station Visibility ---")
    try:
        from analyses.astrodynamics.visibility import compute_contact_windows, write_visibility_json  # noqa: PLC0415

        stations: list[dict[str, Any]] = yaml.safe_load(
            Path("data/ground_stations.yaml").read_text()
        ).get("ground_stations", [])
        # Resolve shared orbit altitude (mirrors pattern at lines ~265-273)
        shared_for_vis = mission.shared
        orbit_alt_km_vis = shared_for_vis.orbit_alt_km
        if hasattr(orbit_alt_km_vis, "value"):
            orbit_alt_km_vis_val = float(orbit_alt_km_vis.value)
        else:
            orbit_alt_km_vis_val = float(orbit_alt_km_vis)
        # Inclination from shared; default 97.5 deg (SSO representative) if absent
        inc_deg_vis = float(
            shared_for_vis.inclination_deg
            if shared_for_vis.inclination_deg is not None
            else 97.5
        )
        # Build mission phases dict using actual coast duration from deorbit results
        # (replaces hardcoded -900 s from Phase 11 / D-06).
        # Keplerian half-transfer from orbit_alt to 120 km EIP — inline to avoid cross-import.
        import math as _math  # noqa: PLC0415
        _r_earth = 6_371.0
        _mu = 398_600.4418
        _r_apo_vis  = _r_earth + orbit_alt_km_vis_val
        _r_peri_vis = _r_earth + 120.0
        _a_vis = (_r_apo_vis + _r_peri_vis) / 2.0
        _coast_s_vis = _math.pi * _math.sqrt(_a_vis ** 3 / _mu)  # half-transfer period
        _burn_epoch_s = -round(_coast_s_vis)
        phases: dict[str, Any] = {
            "deorbit": {"start_s": _burn_epoch_s, "end_s": 0},
            "entry": {"start_s": 0, "end_s": 210},
            "descent": {"start_s": 210, "end_s": 700},
        }
        visibility_results: dict[str, Any] = {}
        for scenario in scenarios_to_run:
            vis = compute_contact_windows(
                orbit_alt_km=orbit_alt_km_vis_val,
                inc_deg=inc_deg_vis,
                stations=stations,
                phases=phases,
                # From the artefact produced at Step 7, not from disk: reading
                # outputs/entry_corridor.json here made blackout evidence depend on
                # whether outputs/ had been cleaned (ADR-0006 rule 3).
                blackout_intervals=entry_corridor.blackout_intervals(),
            )
            visibility_results[scenario.name] = vis
        write_visibility_json(visibility_results, "outputs/visibility.json")
        module_status["visibility"] = "pass"
    except Exception as exc:
        print(f"Visibility error: {exc}")
        module_status["visibility"] = "error"

    # The completed artefact is augmented in memory, then written once.  Later
    # consumers receive this value rather than parsing the output back from disk.
    entry_corridor = add_eip_ground_station_contact(
        entry_corridor, mission, scenarios_to_run, status
    )
    write_entry_corridor(entry_corridor, status)

    # Step 6.6: Propulsion trade
    # NOTE: Relocated to run AFTER Step 7.6 (Ground Station Visibility) so that
    # outputs/visibility.json is always written before the trade reads it.
    # Previously this lived between Step 6 (Deorbit) and Step 7 (Entry Corridor);
    # on a cold run the trade saw visibility.json absent and short-circuited
    # `_contact_covers_burn(None) → True`, while a warm run saw it present
    # and computed False — producing nondeterministic trade_study.json
    # between cold/warm runs (Plan 17-03 fix). Step 7.6 itself depends on
    # outputs/entry_corridor.json (Step 7) for blackout intervals, so the
    # full ordering is now: 6 (deorbit) → 7 (corridor) → 7.6 (visibility) →
    # 6.6 (propulsion trade) → 7.65 (groundtrack) → ...
    print("\n--- Propulsion Trade ---")
    try:
        from analyses.propulsion.propulsion import evaluate_deorbit_options  # noqa: PLC0415

        vis_path = Path("outputs/visibility.json")
        visibility_results_for_trade: dict[str, Any] | None = None
        if vis_path.exists():
            try:
                visibility_results_for_trade = json.loads(vis_path.read_text())
            except json.JSONDecodeError:
                visibility_results_for_trade = None

        bus_options_raw = getattr(mission, "spacecraft_bus_options", []) or []

        prop_trade_results: dict[str, Any] = {}
        # Phase 26 / STEP2-06 — separate dict for Hosted_IOD deorbit records
        # written under trade_study.deorbit.Hosted_IOD (see post-loop merge).
        hosted_iod_deorbit_records: dict[str, Any] = {}
        # Phase 26 / Plan 26-05 / D-15 — comms_trade.Hosted_IOD branch records
        # written under trade_study.comms_trade.Hosted_IOD (see post-loop merge).
        # Contains science-data budget + per-platform feasibility flags driving REQ-MA-06.
        hosted_iod_comms_records: dict[str, Any] = {}
        for scenario in scenarios_to_run:
            propulsion = (
                getattr(scenario.subsystems, "propulsion_type", None) or ""
            ) if scenario.subsystems else ""

            # Phase 26 / STEP2-06 (D-09) — hosted architectures with no Lumai propulsion
            # still need a propulsion trade against the carry-platform's own thruster,
            # using host wet mass + host propellant capacity (NOT Lumai entry mass).
            _arch_value = str(getattr(scenario, "architecture", "") or "")
            is_hosted = (
                ScenarioFeature.uses_host_regulated_thermal
                in scenario_features_by_architecture.get(_arch_value, frozenset())
            )

            if propulsion.lower() in ("none", "") and not is_hosted:
                continue

            if propulsion.lower() in ("none", "") and is_hosted:
                deorbit_for_scenario = deorbit_results.get(scenario.name, {})
                dv_deorbit_ms = float(deorbit_for_scenario.get("delta_v_total_ms", 0.0))

                # σ_EIP_km dispersion — leverage default burn accuracy onto downrange.
                import math as _math  # noqa: PLC0415
                _R_earth_m = 6_371_000.0
                _mu_m3_s2 = 3.986004418e14
                _h_burn_km = orbit_alt_km_value
                _r_burn = _R_earth_m + _h_burn_km * 1000.0
                _v_c = _math.sqrt(_mu_m3_s2 / _r_burn)
                _gamma_eip_deg = abs(
                    entry_corridor.nominal_fpa_deg(scenario.name)
                )
                _gamma_eip_rad = _math.radians(_gamma_eip_deg)
                _accuracy_frac = 0.02
                _timing_acc_s = 1.0
                _dv_mag_err_ms = _accuracy_frac * dv_deorbit_ms
                _dv_timing_err_ms = _timing_acc_s * _v_c
                _worst_err_ms = max(_dv_mag_err_ms, _dv_timing_err_ms)
                _sin_gamma = max(_math.sin(_gamma_eip_rad), 1e-6)
                _sigma_eip_km = (_worst_err_ms / _sin_gamma) / 1000.0

                hosted_iod_deorbit_records[scenario.name] = {
                    "selected_delta_v_m_s": dv_deorbit_ms,
                    "sigma_EIP_km": _sigma_eip_km,
                }

                prop_trade_results[scenario.name] = []
                print(
                    f"[propulsion_trade/{scenario.name}] hosted: deorbit ΔV={dv_deorbit_ms:.1f} m/s "
                    f"σ_EIP_km={_sigma_eip_km:.2f}"
                )

                # comms_trade.Hosted_IOD — science data constants from concept payload spec.
                _pl_for_rate = (
                    getattr(getattr(scenario, "vehicle", None), "payload", None)
                )
                _SCIENCE_DATA_RATE_KBPS = float(  # noqa: N806
                    getattr(_pl_for_rate, "science_data_rate_kbps", None) or 0.5
                )
                _MISSION_DAYS = float(  # noqa: N806
                    getattr(scenario, "mission_duration_days", 90.0) or 90.0
                )
                _science_volume_Mb = (  # noqa: N806
                    _SCIENCE_DATA_RATE_KBPS * _MISSION_DAYS * 86400.0 / 1000.0
                )

                _vis = visibility_results_for_trade or {}
                _arch_block = _vis.get(scenario.name, {}) if isinstance(_vis, dict) else {}
                _total_contact_s = 0.0
                # Track best GS (highest contact time) for gs_passes_per_day derivation.
                # compute_contact_windows scans 3 orbital periods, so:
                #   passes_per_day = best_station_window_count × (orbits_per_day / 3)
                _best_station_contact_s = 0.0
                _best_station_wins = 0
                if isinstance(_arch_block, dict):
                    for _station_data in _arch_block.values():
                        if not isinstance(_station_data, dict):
                            continue
                        _stn_contact_s = 0.0
                        _stn_wins = 0
                        for _w in (_station_data.get("windows") or []):
                            if not isinstance(_w, dict):
                                continue
                            try:
                                _dur = float(_w["end_s"]) - float(_w["start_s"])
                                _stn_contact_s += _dur
                                _stn_wins += 1
                            except (KeyError, TypeError, ValueError):
                                continue
                        _total_contact_s += _stn_contact_s
                        if _stn_contact_s > _best_station_contact_s:
                            _best_station_contact_s = _stn_contact_s
                            _best_station_wins = _stn_wins

                # Orbital access estimate from best GS windows
                _R_E_KM = 6371.0
                _r_km_comms = _R_E_KM + orbit_alt_km_value
                _T_s_comms = 2.0 * _math.pi * _math.sqrt(_r_km_comms**3 / 398600.4418)
                _n_day_comms = 86400.0 / _T_s_comms
                _gs_passes_per_day = max(1, round(_best_station_wins * _n_day_comms / 3.0))
                _pass_duration_min = round(
                    (_best_station_contact_s / 60.0) / _best_station_wins, 1
                ) if _best_station_wins > 0 else 5.0

                # Build onorbit rows from cubesat_platforms + their onorbit_comms specs.
                # Worst-case slant range at minimum elevation 5° (sizing convention).
                _MIN_EL_RAD = _math.radians(5.0)
                _r_orbit_km = _R_E_KM + orbit_alt_km_value
                _slant_range_km = (
                    _math.sqrt(_r_orbit_km**2 - _R_E_KM**2 * _math.cos(_MIN_EL_RAD)**2)
                    - _R_E_KM * _math.sin(_MIN_EL_RAD)
                )

                _cubesat_platforms = getattr(mission, "cubesat_platforms", None) or []
                _onorbit_rows: list[dict[str, Any]] = []
                for _bus in _cubesat_platforms:
                    _oc = getattr(_bus, "onorbit_comms", None) or {}
                    if not isinstance(_oc, dict):
                        _oc = {}
                    try:
                        _allocated = float(_oc.get("allocated_downlink_kbps", 0.0))
                    except (TypeError, ValueError):
                        _allocated = 0.0
                    if _allocated > 0.0:
                        _required_s = (_science_volume_Mb * 1e6) / (_allocated * 1000.0)
                    else:
                        _required_s = float("inf")
                    # Scale 3-period contact scan to the full mission duration so the
                    # feasibility check compares total available contact over the mission
                    # against total download time required for the mission science volume.
                    # _n_day_comms = orbits/day; /3 normalises the 3-period scan to per-day.
                    _mission_contact_s = (
                        _total_contact_s * (_n_day_comms / 3.0) * _MISSION_DAYS
                    )
                    if _mission_contact_s > 0.0 and _required_s != float("inf"):
                        _margin_fraction = (_mission_contact_s - _required_s) / _mission_contact_s
                    elif _mission_contact_s > 0.0:
                        _margin_fraction = -1.0
                    else:
                        _margin_fraction = -1.0
                    _feasible = (
                        _required_s <= _mission_contact_s
                        and _allocated > 0.0
                        and _mission_contact_s > 0.0
                    )

                    # Downlink + uplink margins — worst-case slant range (5° minimum elevation).
                    _dl_margin_dB: float | None = None
                    _ul_margin_dB: float | None = None
                    try:
                        from analyses.comms.comms import link_margin as _link_margin_fn  # noqa: PLC0415
                        _freq = float(_oc.get("freq_MHz") or 0.0)
                        _tx_w = float(_oc.get("tx_power_W") or 0.0)
                        _tx_g = float(_oc.get("tx_gain_dBi") or 0.0)
                        _gs_gt = float(_oc.get("gs_gt_dB_K") or -15.0)
                        _rate_bps = _allocated * 1000.0
                        if _freq > 0.0 and _tx_w > 0.0 and _rate_bps > 0.0:
                            _eirp_dBW = 10.0 * _math.log10(_tx_w) + _tx_g  # noqa: N806
                            _dl_margin_dB = _link_margin_fn(
                                freq_MHz=_freq,
                                range_km=_slant_range_km,
                                eirp_dBW=_eirp_dBW,
                                gt_dB_K=_gs_gt,
                                data_rate_bps=_rate_bps,
                            )
                        # Uplink: GS transmits telecommand at 1.2 kbps (standard CubeSat TC rate).
                        _gs_eirp = _oc.get("gs_uplink_eirp_dBW")
                        _sat_gt = _oc.get("sat_rx_gt_dB_K")
                        _tc_rate_bps = 1200.0  # 1.2 kbps uplink command rate
                        if _freq > 0.0 and _gs_eirp is not None and _sat_gt is not None:
                            _ul_margin_dB = _link_margin_fn(
                                freq_MHz=_freq,
                                range_km=_slant_range_km,
                                eirp_dBW=float(_gs_eirp),
                                gt_dB_K=float(_sat_gt),
                                data_rate_bps=_tc_rate_bps,
                            )
                    except Exception:  # noqa: BLE001
                        _dl_margin_dB = None
                        _ul_margin_dB = None

                    _onorbit_rows.append({
                        "name": f"{_bus.vendor} {_bus.model}".strip(),
                        "vendor": _bus.vendor,
                        "host_link_type": _oc.get("bus_link_type"),
                        "freq_MHz": _oc.get("freq_MHz"),
                        "allocated_rate_kbps": _allocated,
                        "download_time_required_s": _required_s,
                        "total_contact_time_s": _mission_contact_s,
                        "margin_fraction": _margin_fraction,
                        "downlink_margin_dB": _dl_margin_dB,
                        "uplink_margin_dB": _ul_margin_dB,
                        "feasible": _feasible,
                        "evidence_quality": _oc.get("evidence_quality", "ASSUMED"),
                        "_source": "cubesat_bus",
                    })

                # Worst-case margin across buses — minimum margin / corresponding freq.
                _wc_margin: float | None = None
                _wc_freq: float | None = None
                _wc_ul_margin: float | None = None
                for _row in _onorbit_rows:
                    _m = _row.get("downlink_margin_dB")
                    if _m is not None:
                        if _wc_margin is None or float(_m) < _wc_margin:
                            _wc_margin = float(_m)
                            _wc_freq = _row.get("freq_MHz")
                    _mu = _row.get("uplink_margin_dB")
                    if _mu is not None:
                        if _wc_ul_margin is None or float(_mu) < _wc_ul_margin:
                            _wc_ul_margin = float(_mu)

                hosted_iod_comms_records[scenario.name] = {
                    "mode": "cubesat_bus_uhf",
                    "science_data_rate_kbps": _SCIENCE_DATA_RATE_KBPS,
                    "science_data_volume_Mb": _science_volume_Mb,
                    "total_contact_time_s": _total_contact_s,
                    "worst_case_downlink_margin_dB": _wc_margin,
                    "worst_case_uplink_margin_dB": _wc_ul_margin,
                    "worst_case_freq_MHz": _wc_freq,
                    "gs_passes_per_day": float(_gs_passes_per_day),
                    "pass_duration_min": float(_pass_duration_min),
                    "onorbit": _onorbit_rows,
                }
                print(
                    f"[comms_trade/{scenario.name}] onorbit rows={len(_onorbit_rows)} "
                    f"total_contact_time_s={_total_contact_s:.0f} "
                    f"feasible={sum(1 for r in _onorbit_rows if r['feasible'])}"
                )

                continue

            deorbit_for_scenario = deorbit_results.get(scenario.name, {})
            dv_ms = float(deorbit_for_scenario.get("delta_v_total_ms", 0.0))
            coast_min = float(deorbit_for_scenario.get("coast_duration_min", 0.0))
            coast_s = coast_min * 60.0
            entry_mass = float(scenario.entry_mass_kg)
            prop_budget = entry_mass * 0.12
            burn_epoch = -coast_s

            try:
                catalogue_results = evaluate_deorbit_options(
                    delta_v_ms=dv_ms,
                    entry_mass_kg=entry_mass,
                    prop_mass_budget_kg=prop_budget,
                    burn_epoch_t=burn_epoch,
                    visibility_results=visibility_results_for_trade,
                    coast_duration_s=coast_s,
                )
            except Exception as inner_exc:  # noqa: BLE001
                print(f"[propulsion_trade/{scenario.name}] catalogue eval error: {inner_exc}")
                catalogue_results = []

            from analyses.types import PropulsionOption  # noqa: PLC0415

            bus_results = []
            for bus in bus_options_raw:
                bus_isp = float(bus.isp_s) if bus.isp_s else 65.0
                bus_opt = PropulsionOption(
                    name=f"{bus.vendor} {bus.model}",
                    isp_s=bus_isp,
                    thrust_N=1.0,
                    burn_power_W=0.0,
                    tank_type=bus.prop_system,
                    trl=bus.trl,
                )
                try:
                    bus_eval = evaluate_deorbit_options(
                        delta_v_ms=dv_ms,
                        entry_mass_kg=entry_mass,
                        prop_mass_budget_kg=prop_budget,
                        burn_epoch_t=burn_epoch,
                        visibility_results=visibility_results_for_trade,
                        candidates=[bus_opt],
                        coast_duration_s=coast_s,
                    )
                    bus_results.extend(bus_eval)
                except Exception as bus_exc:  # noqa: BLE001
                    print(f"[propulsion_trade/{scenario.name}/bus] {bus.vendor} error: {bus_exc}")

            all_results = [dataclasses.asdict(r) for r in catalogue_results]
            bus_dicts = [dataclasses.asdict(r) for r in bus_results]
            for bd in bus_dicts:
                bd["_source"] = "bus"
            prop_trade_results[scenario.name] = all_results + bus_dicts

        ts_path = Path("outputs/trade_study.json")
        if ts_path.exists():
            try:
                ts_existing = json.loads(ts_path.read_text())
            except json.JSONDecodeError:
                ts_existing = {}
            ts_existing["propulsion_trade"] = prop_trade_results
            # Phase 26 / STEP2-06 — merge Hosted_IOD records into trade_study.deorbit.
            if hosted_iod_deorbit_records:
                deorbit_block = ts_existing.setdefault("deorbit", {})
                # Single canonical key (Hosted_IOD); if multiple hosted scenarios exist,
                # surface the first one as Hosted_IOD and keep per-scenario keys alongside.
                _first_name = next(iter(hosted_iod_deorbit_records))
                deorbit_block["Hosted_IOD"] = hosted_iod_deorbit_records[_first_name]
                for _name, _rec in hosted_iod_deorbit_records.items():
                    if _name != _first_name:
                        deorbit_block[_name] = _rec
            # Phase 26 / Plan 26-05 / D-15 — merge Hosted_IOD comms records into
            # trade_study.comms_trade.  Same canonical-key pattern as deorbit.
            if hosted_iod_comms_records:
                comms_block = ts_existing.setdefault("comms_trade", {})
                _first_comms_name = next(iter(hosted_iod_comms_records))
                comms_block["Hosted_IOD"] = hosted_iod_comms_records[_first_comms_name]
                for _cname, _crec in hosted_iod_comms_records.items():
                    if _cname != _first_comms_name:
                        comms_block[_cname] = _crec
            ts_path.write_text(json.dumps(ts_existing, indent=2))
        else:
            payload: dict[str, Any] = {"propulsion_trade": prop_trade_results}
            if hosted_iod_deorbit_records:
                _first_name = next(iter(hosted_iod_deorbit_records))
                payload["deorbit"] = {"Hosted_IOD": hosted_iod_deorbit_records[_first_name]}
            if hosted_iod_comms_records:
                _first_comms_name = next(iter(hosted_iod_comms_records))
                payload["comms_trade"] = {"Hosted_IOD": hosted_iod_comms_records[_first_comms_name]}
            ts_path.write_text(json.dumps(payload, indent=2))

        module_status["propulsion_trade"] = "pass"
        print(f"[propulsion_trade] evaluated {sum(len(v) for v in prop_trade_results.values())} options across {len(prop_trade_results)} scenarios")
        if hosted_iod_deorbit_records:
            print(f"[propulsion_trade] hosted: {len(hosted_iod_deorbit_records)} scenarios → trade_study.deorbit.Hosted_IOD")
        if hosted_iod_comms_records:
            print(f"[comms_trade] hosted: {len(hosted_iod_comms_records)} scenarios → trade_study.comms_trade.Hosted_IOD")
    except Exception as exc:
        print(f"Propulsion trade error: {exc}")
        module_status["propulsion_trade"] = "error"

    # Step 7.65: Groundtrack arc (VIS-05 / Option B)
    # Derives EIP lat/lon from recovery zone back-projection, then writes the full
    # sub-satellite arc (de-orbit burn → EIP → touchdown) to outputs/groundtrack.json.
    print("\n--- Groundtrack Arc ---")
    try:
        from analyses.astrodynamics.visibility import back_calculate_eip, ground_track_arc  # noqa: PLC0415

        recovery_raw = getattr(mission, "recovery_zone", None) or {}
        if hasattr(recovery_raw, "model_dump"):
            recovery_raw = recovery_raw.model_dump()
        rec_lat = float(recovery_raw.get("centre_lat_deg", 51.5))
        rec_lon = float(recovery_raw.get("centre_lon_deg", -1.8))

        groundtrack_results: dict[str, Any] = {}
        for scenario in scenarios_to_run:
            entry_dr_km = entry_corridor.entry_downrange_km(scenario.name)
            if entry_dr_km <= 0.0:
                entry_dr_km = 1050.0  # fallback if corridor not yet computed

            eip_lat, eip_lon = back_calculate_eip(
                recovery_lat_deg=rec_lat,
                recovery_lon_deg=rec_lon,
                incl_deg=inc_deg_vis,
                entry_downrange_km=entry_dr_km,
            )

            # De-orbit arc: Keplerian orbital mechanics from burn to EIP (t<0 only).
            # Orbital mechanics do NOT apply during atmospheric entry, so the arc
            # stops at t=0 (EIP).  Entry+descent is interpolated separately below.
            deorbit_pts = ground_track_arc(
                eip_lat_deg=eip_lat,
                eip_lon_deg=eip_lon,
                incl_deg=inc_deg_vis,
                orbit_alt_km=orbit_alt_km_vis_val,
                t_start_s=float(_burn_epoch_s),
                t_end_s=0.0,
                n_points=200,
            )
            for pt in deorbit_pts:
                pt["phase"] = "deorbit"

            # Entry+descent: linear lat/lon interpolation from EIP to recovery zone.
            # NOTE: this is a flat-Earth approximation. Cross-track error is ~5-15 km
            # for typical ~550 km EIP-to-recovery segments at MCR fidelity.
            # This correctly bounds horizontal downrange to the actual ~1050 km
            # rather than the ~4000 km orbital-velocity overshoot.
            n_entry = 100
            _entry_end_t = 530.0
            entry_pts: list[dict[str, Any]] = []
            for _i in range(n_entry):
                _frac = _i / (n_entry - 1)
                _t = _frac * _entry_end_t
                _phase = "entry" if _t <= 210.0 else "descent"
                entry_pts.append({
                    "lat_deg": eip_lat + _frac * (rec_lat - eip_lat),
                    "lon_deg": eip_lon + _frac * (rec_lon - eip_lon),
                    "t_s": _t,
                    "phase": _phase,
                })

            arc_points = deorbit_pts + entry_pts

            # Burn and EIP lat/lon for marker overlay
            burn_pt = arc_points[0] if arc_points else {}
            groundtrack_results[scenario.name] = {
                "eip_lat_deg": round(eip_lat, 4),
                "eip_lon_deg": round(eip_lon, 4),
                "burn_lat_deg": round(burn_pt.get("lat_deg", eip_lat), 4),
                "burn_lon_deg": round(burn_pt.get("lon_deg", eip_lon), 4),
                "recovery_lat_deg": rec_lat,
                "recovery_lon_deg": rec_lon,
                "entry_downrange_km": round(entry_dr_km, 1),
                "arc": arc_points,
            }
            print(
                f"[groundtrack/{scenario.name}] EIP=({eip_lat:.2f}°N, {eip_lon:.2f}°E) "
                f"downrange={entry_dr_km:.1f} km  arc_pts={len(arc_points)}"
            )

        Path("outputs/groundtrack.json").write_text(json.dumps(groundtrack_results, indent=2))
        module_status["groundtrack"] = "pass"
    except Exception as exc:
        print(f"Groundtrack error: {exc}")
        module_status["groundtrack"] = "error"

    run_launch_vehicle_trade_step(
        mission,
        status,
        scenarios_to_run,
    )
    run_inclination_visibility_step(
        mission,
        status,
        scenarios_to_run,
        entry_corridor,
    )
    # Step 8: Requirements generation (MDA-12)
    print("\n--- Requirements Generation ---")
    try:
        run_requirements_gen(
            mission,
            corridor_records_by_concept(entry_corridor, mission, scenarios_to_run),
            df_sweep,
        )
        module_status["requirements_gen"] = "pass"
    except Exception as exc:
        print(f"requirements_gen error: {exc}")
        module_status["requirements_gen"] = "error"

    # Step 9: Risk register (MDA-13)
    print("\n--- Risk Register ---")
    try:
        run_risk_register(mission)
        module_status["risk_register"] = "pass"
    except Exception as exc:
        print(f"risk_register error: {exc}")
        module_status["risk_register"] = "error"

    # driver_closure_table is built in Step 10.6 (after Jacobian) and re-used in Step 10.7.
    # Initialised to None here so Step 10.7 guard works even if Step 10.6 fails or skips.
    driver_closure_table: Any = None

    # Step 10.4: Budget Post-processing (Phase 24 / BUDGET-02 + BUDGET-03 + BUDGET-04)
    # Mutates mr_by_arch[*] with mass_properties, payload_thermal_budget, pointing_budget.
    # Runs in main process only (Pitfall 4: never mutate inside Pool.map workers).
    print("\n--- Step 10.4: Budget Post-processing ---")
    n_cog = 0
    n_thermal = 0
    n_pointing = 0
    try:
        import math as _math_budget  # noqa: PLC0415

        from analyses.adcs.pointing_budget import (  # noqa: PLC0415
            compute_pointing_budget,
        )
        from analyses.mass_properties import compute_cog  # noqa: PLC0415
        from analyses.structures.thermal_budget import (  # noqa: PLC0415
            payload_thermal_budget,
        )
        from analyses.structures.thermal_orbital import (  # noqa: PLC0415
            orbital_thermal_balance,
        )
        from analyses.types import TPSResult  # noqa: PLC0415

        if not mr_by_arch:
            module_status["budget_postproc"] = "skipped"
            print("[budget_postproc] skipped: mr_by_arch is empty")
        else:
            # Build a lookup of concept-by-architecture for vehicle_block +
            # geometry_layout access. mr.architecture is the declared key.
            # string (e.g. "stage_ride", "hosted_cubelab_iod", "free_flyer_inhouse").
            concept_by_arch: dict[str, Any] = {}
            for _s in scenarios_to_run:
                _arch_v = str(getattr(_s, "architecture", "") or "")
                if _arch_v:
                    concept_by_arch[_arch_v] = _s

            for arch_name, mr in mr_by_arch.items():
                concept = concept_by_arch.get(arch_name)
                if concept is None or getattr(concept, "vehicle", None) is None:
                    continue
                vehicle_block = concept.vehicle
                geometry_layout = getattr(vehicle_block, "geometry_layout", None)
                segments = getattr(mr, "segments", None)

                def _seg_get(
                    key: str,
                    attr: str,
                    default: float = 0.0,
                    _segments: Any = segments,
                ) -> float:
                    """Safe segment-attribute extraction; returns float default if missing."""
                    if _segments is None:
                        return default
                    try:
                        seg = (
                            _segments.get(key) if hasattr(_segments, "get") else None
                        )
                    except (AttributeError, KeyError, TypeError):
                        return default
                    if seg is None:
                        return default
                    # seg can be Data, dict, or a typed Result dataclass.
                    val = (
                        seg.get(attr) if hasattr(seg, "get")
                        else getattr(seg, attr, None)
                    )
                    try:
                        return float(val) if val is not None else default
                    except (TypeError, ValueError):
                        return default

                # ── CoG / mass properties (BUDGET-03) ──────────────────────
                if geometry_layout is not None:
                    try:
                        # Entry segment carries tps_mass_kg (total) and recovery_mass_kg.
                        # Split TPS approximately into forebody (1 - backshell_frac) and
                        # backshell (backshell_frac) per VehicleBlock.backshell_tps_frac,
                        # falling back to 0.2 (typical backshell fraction).
                        tps_total = _seg_get("entry", "tps_mass_kg", 0.0)
                        backshell_frac = (
                            float(vehicle_block.backshell_tps_frac)
                            if getattr(vehicle_block, "backshell_tps_frac", None)
                            is not None
                            else 0.2
                        )
                        tps_forward_mass = tps_total * backshell_frac
                        tps_aft_mass = tps_total - tps_forward_mass

                        # Propulsion mass: cold-gas systems are sub-kg. For
                        # architectures without propulsion (stage_ride / hosted_*)
                        # this is 0.0 — geometry_layout.subsystem_centroids carries
                        # propulsion=0.0 so the zero-mass short-circuit in
                        # compute_cog skips the centroid lookup.
                        has_propulsion = arch_name not in (
                            "stage_ride", "hosted_iod", "hosted_cubelab_iod",
                        )
                        propulsion_mass = 0.5 if has_propulsion else 0.0

                        component_masses = {
                            "tps_aft":     tps_aft_mass,
                            "propulsion":  propulsion_mass,
                            "eps":         _seg_get("on_orbit", "solar_mass_kg", 0.0)
                                           + _seg_get("on_orbit", "battery_mass_kg", 0.5),
                            "adcs":        _seg_get("on_orbit", "adcs_mass_kg", 1.0),
                            "payload":     float(vehicle_block.payload.mass_kg),
                            "recovery":    _seg_get("entry", "recovery_mass_kg", 0.0),
                            "tps_forward": tps_forward_mass,
                        }
                        # Deorbit segment tag is "deorbit_burn" (Phase 18 segment).
                        propellant_mass_kg = _seg_get(
                            "deorbit_burn", "propellant_mass_kg", 0.0,
                        )

                        mr.mass_properties = compute_cog(
                            vehicle_block,
                            geometry_layout,
                            component_masses,
                            propellant_mass_kg=propellant_mass_kg,
                        )
                        n_cog += 1
                    except Exception as exc_inner:  # noqa: BLE001
                        print(f"[budget_postproc/{arch_name}] CoG error: {exc_inner}")

                # ── Payload thermal budget (BUDGET-02) ─────────────────────
                # Skip for non-recovery architectures (D-11 — function returns None
                # anyway, but skip cheaply to avoid building inputs).
                if arch_name not in (
                    "stage_ride", "hosted_iod", "hosted_cubelab_iod",
                ):
                    try:
                        # Reconstruct a minimal TPSResult from segment scalars.
                        # Only tps_thickness_m is read by payload_thermal_budget;
                        # other fields are zeros / defaults for the dataclass.
                        tps_thickness_m = _seg_get("entry", "tps_thickness_m", 0.0)
                        peak_heat_flux_W_m2 = _seg_get(  # noqa: N806
                            "entry", "peak_heating_rate_W_m2", 0.0,
                        )

                        # Compute ThermalOrbitalResult inline. on_orbit segment does
                        # not store the typed object; recompute from the same
                        # constants used in missions/segments/on_orbit.py.
                        diameter_m = float(vehicle_block.diameter_m)
                        frontal_area_m2 = _math_budget.pi * (diameter_m / 2.0) ** 2
                        # Eclipse fraction default for 550 km LEO ≈ 0.36; use the
                        # orbital_period helper to get the exact value when possible.
                        try:
                            from analyses.astrodynamics.orbit import (  # noqa: PLC0415
                                orbital_period,
                            )
                            _alt_km = getattr(
                                getattr(mission, "shared", None),
                                "orbit_alt_km",
                                550.0,
                            )
                            if hasattr(_alt_km, "value"):
                                _alt_km = _alt_km.value
                            eclipse_fraction = float(
                                orbital_period(float(_alt_km)).eclipse_fraction
                            )
                        except Exception:  # noqa: BLE001
                            eclipse_fraction = 0.36
                        thermal_orbital = orbital_thermal_balance(
                            area_m2=frontal_area_m2,
                            absorptivity=0.3,
                            emissivity=0.85,
                            eclipse_fraction=eclipse_fraction,
                        )

                        if tps_thickness_m > 0.0 and peak_heat_flux_W_m2 > 0.0:
                            synthetic_tps = TPSResult(
                                tps_thickness_m=tps_thickness_m,
                                tps_areal_density_kg_m2=0.0,
                                forebody_tps_mass_kg=0.0,
                                backshell_tps_mass_kg=0.0,
                                total_tps_mass_kg=_seg_get(
                                    "entry", "tps_mass_kg", 0.0,
                                ),
                                recession_depth_m=0.0,
                                hbi_thickness_m=0.0,
                                feasible=True,
                                constraint_violated=None,
                            )

                            # TPS k_W_mK from catalogue (D-12 / Pitfall 1).
                            tps_k_W_mK_val = 0.06  # PICA default  # noqa: N806
                            if (
                                registry is not None
                                and arch_name in _DEFAULT_PRODUCTS_BY_ARCH
                            ):
                                tps_tag = _DEFAULT_PRODUCTS_BY_ARCH[arch_name].get(
                                    "tps",
                                )
                                if tps_tag is not None:
                                    try:
                                        tps_product = registry.product(tps_tag)
                                        tps_k_W_mK_val = float(  # noqa: N806
                                            tps_product.performance["k_W_mK"]
                                        )
                                    except (KeyError, AttributeError):
                                        pass

                            mr.payload_thermal_budget = payload_thermal_budget(
                                thermal_orbital=thermal_orbital,
                                tps_result=synthetic_tps,
                                payload=vehicle_block.payload,
                                tps_k_W_mK=tps_k_W_mK_val,
                                peak_heat_flux_W_m2=peak_heat_flux_W_m2,
                                architecture=arch_name,
                            )
                            if mr.payload_thermal_budget is not None:
                                n_thermal += 1
                    except Exception as exc_inner:  # noqa: BLE001
                        print(
                            f"[budget_postproc/{arch_name}] thermal error: "
                            f"{exc_inner}"
                        )

                # ── Pointing budget (BUDGET-04) ────────────────────────────
                try:
                    mass_kg = (
                        mr.mass_properties.total_dry_mass_kg
                        if mr.mass_properties is not None
                        else float(vehicle_block.payload.mass_kg) + 2.0
                    )
                    max_torque_mNm_val = 0.5  # noqa: N806  # Sinclair RW-0.01 default
                    if (
                        registry is not None
                        and arch_name in _DEFAULT_PRODUCTS_BY_ARCH
                    ):
                        rw_tag = _DEFAULT_PRODUCTS_BY_ARCH[arch_name].get(
                            "adcs_reaction_wheel",
                        )
                        if rw_tag is not None:
                            try:
                                rw_product = registry.product(rw_tag)
                                max_torque_mNm_val = float(  # noqa: N806
                                    rw_product.performance["max_torque_mNm"]
                                )
                            except (KeyError, AttributeError):
                                pass

                    mr.pointing_budget = compute_pointing_budget(
                        mass_kg=mass_kg,
                        length_m=float(vehicle_block.length_m),
                        diameter_m=float(vehicle_block.diameter_m),
                        max_torque_mNm=max_torque_mNm_val,
                        pointing_requirement_deg=1.0,  # TODO Phase 25: MISSION.yaml
                        architecture=arch_name,
                    )
                    if mr.pointing_budget is not None:
                        n_pointing += 1
                except Exception as exc_inner:  # noqa: BLE001
                    print(
                        f"[budget_postproc/{arch_name}] pointing error: "
                        f"{exc_inner}"
                    )

            module_status["budget_postproc"] = (
                "pass" if (n_cog + n_thermal + n_pointing) > 0 else "skipped"
            )
            print(
                f"[budget_postproc] {n_cog} CoG, {n_thermal} thermal, "
                f"{n_pointing} pointing budgets computed"
            )
    except Exception as exc:  # noqa: BLE001
        print(f"Budget post-processing error: {exc}")
        module_status["budget_postproc"] = "error"

    # Step 10.4b: Budget enrichment writes (Phase 26 / Plan 26-06 / D-20..D-23)
    # Patches each mr's entry/on_orbit segments with fields that require external
    # data (entry-corridor artefact, MISSION.yaml concept) not available inside segments.
    #
    #   entry segment:
    #     - tps_forebody/backshell_mass_kg  (D-20; from entry-corridor TPS sizing)
    #     - dry_mass_kg, entry_mass_kg, system_contingency_kg, budgeted_total_kg,
    #       mass_margin_kg                  (D-21; MISSION.yaml + 20% contingency rule)
    #     - payload_mass_kg, structure_mass_kg, battery_mass_kg  (all architectures)
    #
    #   on_orbit segment:
    #     hosted_* path:
    #       battery_capacity_Wh = battery_mass_kg × 150 Wh/kg   (D-23; MISSION.yaml alloc)
    #       eclipse_energy_Wh   = eclipse-mode biology power × eclipse duration
    #       solar_array_power_W = 0.0                            (bus provides solar)
    #       quiescent_W, payload_active_W, _pl_*, comms_tx_W    (biology breakdown)
    #       data_rate_kbps, downlink/uplink_margin_dB, gs_passes_per_day, pass_duration_min
    #     non-hosted path:
    #       on_orbit.evaluate() already wrote battery_capacity_Wh, eclipse_energy_Wh,
    #       solar_array_power_W (EoL-adjusted). Only ensure solar_eol_factor is set.
    #
    # Runs in main process only (Pitfall 4). All writes wrapped in try/except.
    print("\n--- Step 10.4b: Budget enrichment (Plan 26-06 D-20..D-23) ---")
    n_tps_split = 0
    n_eol_solar = 0
    n_mass_margin = 0
    try:
        from analyses.astrodynamics.orbit import orbital_period  # noqa: PLC0415
        from analyses.structures.thermal_tps import (  # noqa: PLC0415
            compute_harlem_sizing,
        )

        if not mr_by_arch:
            print("[budget_enrich] skipped: mr_by_arch is empty")
        else:
            # Re-use concept_by_arch built above if available; otherwise rebuild.
            concept_by_arch_enrich: dict[str, Any] = {}
            for _s in scenarios_to_run:
                _arch_v = str(getattr(_s, "architecture", "") or "")
                if _arch_v:
                    concept_by_arch_enrich[_arch_v] = _s

            for arch_name_e, mr_e in mr_by_arch.items():
                concept_e = concept_by_arch_enrich.get(arch_name_e)
                if concept_e is None:
                    continue
                scenario_name = getattr(concept_e, "name", None)
                segments_e = getattr(mr_e, "segments", None)
                if segments_e is None or scenario_name is None:
                    continue
                scenario_features = scenario_features_by_architecture.get(
                    arch_name_e, frozenset()
                )
                uses_host_regulated_thermal = (
                    ScenarioFeature.uses_host_regulated_thermal in scenario_features
                )

                # ── Mass margin trio + TPS split (D-20, D-21) ────────────
                # Resolve entry-like segment in priority order.
                entry_seg_e = None
                try:
                    for _seg_key in ("entry", "stage_disposal_ride",
                                     "destructive_entry", "natural_decay"):
                        cand = (segments_e.get(_seg_key)
                                if hasattr(segments_e, "get") else None)
                        if cand is not None:
                            entry_seg_e = cand
                            break
                except (AttributeError, KeyError, TypeError):
                    entry_seg_e = None

                on_orbit_seg_e = None
                try:
                    on_orbit_seg_e = (segments_e.get("on_orbit")
                                      if hasattr(segments_e, "get") else None)
                except (AttributeError, KeyError, TypeError):
                    on_orbit_seg_e = None

                # entry_mass_kg from scenario (input to MDA).
                try:
                    entry_mass_kg = float(getattr(concept_e, "entry_mass_kg", 0.0))
                except (TypeError, ValueError):
                    entry_mass_kg = 0.0

                # Resolve "dry_mass_kg" pragmatically:
                #   - hosted_*: descent capsule dry == entry_mass_kg (battery + bus
                #     stays on host platform; not in entry mass).
                #   - everyone else: total_mass_kg − propellant_mass_kg if both
                #     non-None, else falls back to entry_mass_kg.
                dry_mass_kg_e: float | None = None
                if arch_name_e in ("hosted_iod", "hosted_cubelab_iod"):
                    dry_mass_kg_e = entry_mass_kg
                else:
                    total_raw = None
                    if entry_seg_e is not None:
                        total_raw = (entry_seg_e.get("total_mass_kg")
                                     if hasattr(entry_seg_e, "get") else None)
                    propellant_raw = 0.0
                    try:
                        deorbit_seg_e = (segments_e.get("deorbit_burn")
                                         if hasattr(segments_e, "get") else None)
                        if deorbit_seg_e is not None:
                            propellant_raw = float((deorbit_seg_e.get(
                                "propellant_mass_kg") if hasattr(
                                deorbit_seg_e, "get") else 0.0) or 0.0)
                    except (AttributeError, KeyError, TypeError, ValueError):
                        propellant_raw = 0.0
                    try:
                        if total_raw is not None:
                            dry_mass_kg_e = float(total_raw) - propellant_raw
                        else:
                            dry_mass_kg_e = entry_mass_kg
                    except (TypeError, ValueError):
                        dry_mass_kg_e = entry_mass_kg

                # Compute & write mass margin trio (D-21).
                if entry_seg_e is not None and dry_mass_kg_e is not None:
                    try:
                        system_contingency_kg = (
                            dry_mass_kg_e * _SYSTEM_CONTINGENCY_FRACTION
                        )
                        budgeted_total_kg = (
                            dry_mass_kg_e * _BUDGETED_TOTAL_MULTIPLIER
                        )
                        mass_margin_kg = entry_mass_kg - budgeted_total_kg
                        entry_seg_e["dry_mass_kg"] = float(dry_mass_kg_e)
                        entry_seg_e["entry_mass_kg"] = float(entry_mass_kg)
                        entry_seg_e["system_contingency_kg"] = float(
                            system_contingency_kg
                        )
                        entry_seg_e["budgeted_total_kg"] = float(budgeted_total_kg)
                        entry_seg_e["mass_margin_kg"] = float(mass_margin_kg)
                        n_mass_margin += 1
                    except (AttributeError, TypeError, ValueError) as exc_mm:
                        print(
                            f"[budget_enrich/{arch_name_e}] mass margin error: "
                            f"{exc_mm}"
                        )

                # TPS forebody / backshell split (D-20) via sizing.m_TPS_kg.
                if entry_seg_e is not None:
                    try:
                        cr_for_arch = entry_corridor.record_for(scenario_name)
                        if isinstance(cr_for_arch, Mapping):
                            q_peak_raw = cr_for_arch.get("q_peak_W_m2")
                            Q_total_raw = cr_for_arch.get("Q_total_J_m2")  # noqa: N806
                            if q_peak_raw is not None and Q_total_raw is not None:
                                sizing_e = compute_harlem_sizing(
                                    q_peak_W_m2=float(q_peak_raw),
                                    Q_total_J_m2=float(Q_total_raw),
                                )
                                m_tps_total = float(sizing_e.m_TPS_kg)
                                entry_seg_e["tps_forebody_mass_kg"] = (
                                    m_tps_total * _TPS_FOREBODY_FRACTION
                                )
                                entry_seg_e["tps_backshell_mass_kg"] = (
                                    m_tps_total * _TPS_BACKSHELL_FRACTION
                                )
                                # Also write the total tps_mass_kg if missing —
                                # gives the extractor a consistent payload.
                                if entry_seg_e.get("tps_mass_kg") is None:
                                    entry_seg_e["tps_mass_kg"] = m_tps_total
                                n_tps_split += 1
                    except (AttributeError, KeyError, TypeError, ValueError) as exc_tps:
                        print(
                            f"[budget_enrich/{arch_name_e}] tps split error: "
                            f"{exc_tps}"
                        )

                # ── Orbital period — shared by hosted + non-hosted power paths ──
                try:
                    _alt_km_e = getattr(
                        getattr(mission, "shared", None), "orbit_alt_km", 550.0,
                    )
                    if hasattr(_alt_km_e, "value"):
                        _alt_km_e = _alt_km_e.value
                    orb_e = orbital_period(float(_alt_km_e))
                    eclipse_fraction_e = orb_e.eclipse_fraction
                    period_s_e = orb_e.period_s
                except Exception:  # noqa: BLE001
                    eclipse_fraction_e = 0.36
                    period_s_e = 5800.0

                # ── Power budget (D-22, D-23) ──────────────────────────────────
                if on_orbit_seg_e is not None:
                    if uses_host_regulated_thermal:
                        # Hosted: cubesat bus provides orbit power.
                        # Battery sized from MISSION.yaml allocation (battery_mass_kg),
                        # not from the MDA orbital loop (which would size for 90-day
                        # primary cell — physically incorrect for a hosted capsule).
                        # Eclipse energy from biology eclipse mode demand.
                        _LI_ION_WH_KG = 150.0  # secondary Li-ion specific energy
                        try:
                            _bat_mass_e = float(
                                getattr(concept_e, "battery_mass_kg", 0.5) or 0.5
                            )
                            _veh_e = getattr(concept_e, "vehicle", None)
                            _pl_e = getattr(_veh_e, "payload", None) if _veh_e else None
                            _bio_e = (
                                getattr(_pl_e, "biological_requirements", None)
                                if _pl_e is not None else None
                            )
                            _avion_e = float((_bio_e.get("avionics_power_W") or 2.0) if _bio_e else 2.0)
                            _pump_e = float((_bio_e.get("media_pump_power_W") or 3.5) if _bio_e else 3.5)
                            _co2_e = float((_bio_e.get("co2_controller_power_W") or 1.5) if _bio_e else 1.5)
                            # Canonical heater source is installed rating. Legacy
                            # daylight/eclipse fields are fallback-only.
                            _heater_installed_e = float(
                                (_bio_e.get("thermal_heater_installed_W") or 0.0) if _bio_e else 0.0
                            )
                            if _heater_installed_e > 0.0:
                                _heat_day_e = _heater_installed_e
                                _heat_ecl_e = _heater_installed_e
                            else:
                                _heat_day_e = float(
                                    (_bio_e.get("thermal_heater_daylight_W") or 3.0) if _bio_e else 3.0
                                )
                                _heat_ecl_e = float(
                                    (_bio_e.get("thermal_heater_eclipse_W") or 8.0) if _bio_e else 8.0
                                )
                            # Worst-case eclipse mode: avionics + eclipse heater + all bio systems
                            _eclipse_mode_W_e = _avion_e + _pump_e + _co2_e + _heat_ecl_e  # noqa: N806
                            _eclipse_energy_e = _eclipse_mode_W_e * (period_s_e / 3600.0) * eclipse_fraction_e  # noqa: N806
                            _cap_Wh_e = _bat_mass_e * _LI_ION_WH_KG  # noqa: N806
                            on_orbit_seg_e["battery_capacity_Wh"] = round(_cap_Wh_e, 3)
                            on_orbit_seg_e["eclipse_energy_Wh"] = round(_eclipse_energy_e, 3)
                            on_orbit_seg_e["solar_array_power_W"] = 0.0  # bus provides solar
                            on_orbit_seg_e["solar_eol_factor"] = None    # not applicable
                            # Biology power breakdown (quiescent / active / sub-rows for Section E)
                            on_orbit_seg_e["quiescent_W"] = _avion_e
                            on_orbit_seg_e["payload_active_W"] = _avion_e + _pump_e + _co2_e + _heat_day_e
                            on_orbit_seg_e["comms_tx_W"] = 0.0  # bus handles comms
                            on_orbit_seg_e["_pl_avionics_W"] = _avion_e
                            on_orbit_seg_e["_pl_media_pump_W"] = _pump_e
                            on_orbit_seg_e["_pl_co2_controller_W"] = _co2_e
                            on_orbit_seg_e["_pl_thermal_heater_W"] = _heat_day_e
                            # Science data rate
                            _dr_e = float(
                                getattr(_pl_e, "science_data_rate_kbps", 0.0) or 0.0
                            ) if _pl_e is not None else 0.0
                            if _dr_e > 0.0:
                                on_orbit_seg_e["data_rate_kbps"] = _dr_e
                            # Payload + structure mass to entry segment
                            if entry_seg_e is not None:
                                _pm_e = float(getattr(concept_e, "payload_mass_kg", 0.0) or 0.0)
                                _am_e = float(getattr(concept_e, "avionics_mass_kg", 0.0) or 0.0)
                                _bm_e = float(getattr(concept_e, "battery_mass_kg", 0.0) or 0.0)
                                _dm_e = float(getattr(concept_e, "dry_mass_initial_kg", 0.0) or 0.0)
                                if _pm_e > 0.0:
                                    entry_seg_e["payload_mass_kg"] = _pm_e
                                    entry_seg_e["battery_mass_kg"] = _bm_e
                                _struct_e = _dm_e - _pm_e - _am_e - _bm_e
                                if _struct_e >= 0.0:
                                    entry_seg_e["structure_mass_kg"] = round(_struct_e, 3)
                            n_eol_solar += 1
                        except (AttributeError, TypeError, ValueError) as exc_hp:
                            print(f"[budget_enrich/{arch_name_e}] hosted power error: {exc_hp}")
                    else:
                        # Non-hosted: on_orbit.evaluate() already wrote battery_capacity_Wh,
                        # eclipse_energy_Wh, and solar_array_power_W (EoL-adjusted).
                        # Only ensure solar_eol_factor is present.
                        try:
                            if (on_orbit_seg_e.get("solar_array_power_W") is not None
                                    and on_orbit_seg_e.get("solar_eol_factor") is None):
                                on_orbit_seg_e["solar_eol_factor"] = _EOL_FACTOR_GAAS
                            # payload_mass_kg: write to entry segment for all non-hosted too
                            if entry_seg_e is not None:
                                _pm_nh = float(getattr(concept_e, "payload_mass_kg", 0.0) or 0.0)
                                if _pm_nh > 0.0 and entry_seg_e.get("payload_mass_kg") is None:
                                    entry_seg_e["payload_mass_kg"] = _pm_nh
                            n_eol_solar += 1
                        except (AttributeError, TypeError, ValueError) as exc_np:
                            print(f"[budget_enrich/{arch_name_e}] non-hosted power error: {exc_np}")

                # ── Link budget: comms records → on_orbit segment (hosted_* only) ──
                if uses_host_regulated_thermal and on_orbit_seg_e is not None:
                    try:
                        _comms_rec = hosted_iod_comms_records.get(scenario_name or "", {})
                        _wc_dl = _comms_rec.get("worst_case_downlink_margin_dB")
                        _wc_ul = _comms_rec.get("worst_case_uplink_margin_dB")
                        _wc_fq = _comms_rec.get("worst_case_freq_MHz")
                        _gs_pday = _comms_rec.get("gs_passes_per_day")
                        _pass_dur = _comms_rec.get("pass_duration_min")
                        if _wc_dl is not None:
                            on_orbit_seg_e["downlink_margin_dB"] = float(_wc_dl)
                        if _wc_ul is not None:
                            on_orbit_seg_e["uplink_margin_dB"] = float(_wc_ul)
                        if _wc_fq is not None:
                            on_orbit_seg_e["freq_MHz"] = float(_wc_fq)
                        if _gs_pday is not None:
                            on_orbit_seg_e["gs_passes_per_day"] = float(_gs_pday)
                        if _pass_dur is not None:
                            on_orbit_seg_e["pass_duration_min"] = float(_pass_dur)
                    except (AttributeError, KeyError, TypeError, ValueError) as exc_lb:
                        print(f"[budget_enrich/{arch_name_e}] link-budget write error: {exc_lb}")

            print(
                f"[budget_enrich] {n_tps_split} TPS-split, "
                f"{n_eol_solar} EoL/battery, "
                f"{n_mass_margin} mass-margin writes"
            )
            module_status["budget_enrich"] = (
                "pass" if (n_tps_split + n_eol_solar + n_mass_margin) > 0
                else "skipped"
            )
    except Exception as exc_enrich:  # noqa: BLE001
        print(f"Budget enrichment error: {exc_enrich}")
        module_status["budget_enrich"] = "error"

    # Step 10.5: Jacobian cache (Phase 20 / EXPORT-05)
    print("\n--- Jacobian Cache ---")
    try:
        from process.jacobian import compute_jacobian  # noqa: PLC0415
        jacobian_cache = compute_jacobian(
            scenarios_to_run=scenarios_to_run,
            build_vehicle_fn=_build_vehicle_from_concept,
            build_mission_fn=_build_mission_for_concept,
            analyses=_build_phase20_analyses(),
            registry=registry,
        )
        Path("outputs/jacobian_cache.json").write_text(
            json.dumps(jacobian_cache, sort_keys=True, indent=2)
        )
        module_status["jacobian"] = "pass"
        print(f"[jacobian] {len(jacobian_cache.get('architectures', {}))} architectures computed")
    except Exception as exc:
        print(f"Jacobian error: {exc}")
        module_status["jacobian"] = "error"

    # Step 10.6: Driver Closure Table (P41.Bundle-B migration)
    # JSON pipeline retired — compute_closure_table() runs reactively
    # in the view layer (app/callbacks/step0_overview.py +
    # app/callbacks/step1_dct.py). The pipeline no longer writes
    # outputs/driver_closure_table.json. build_driver_closure_table
    # stays in process.arch_select as the legacy reference for
    # tests/test_arch_select.py + tests/test_p41_bundle_b_dct.py.
    print("\n--- Driver Closure Table ---")
    try:
        if mr_by_arch:
            from process.arch_select import build_driver_closure_table  # noqa: PLC0415

            # Pipeline does not currently persist robustness outputs at this stage.
            # Build the table from nominal MissionResults and an empty robustness map.
            driver_closure_table = build_driver_closure_table(
                nominal_results=mr_by_arch,
                robustness_results={},
            )
            module_status["driver_closure_table"] = "pass"
            print(
                f"[driver_closure_table] {len(driver_closure_table.rows)} rows x "
                f"{len(driver_closure_table.architectures)} archs written"
            )
        else:
            module_status["driver_closure_table"] = "skipped"
            print("[driver_closure_table] skipped: no MissionResults from segment walker")
    except Exception as exc:  # noqa: BLE001
        print(f"Driver Closure Table error: {exc}")
        module_status["driver_closure_table"] = "error"

    # Step 11: Cost column injection — adds cost_* columns to solution_space.parquet
    # and appends programme_sweep rows (one per named configuration).
    print("\n--- Step 11: Cost Column Injection ---")
    try:
        import pandas as _pd  # noqa: PLC0415

        from analyses.cost.schedule import compute_programme_configs  # noqa: PLC0415
        from analyses.cost.sscm import (  # noqa: PLC0415
            compute_analogy_heuristic,
            compute_programme_wraps,
            compute_sscm_by_subsystem,
        )

        # Operates on the in-memory frame (TD-055). This used to read
        # `solution_space.parquet` and write it back, which on a cold run meant
        # reading whatever earlier step had written it and on a warm run could
        # mean reading a previous run's file.
        if df_sweep is not None and not df_sweep.empty:
            _df_ss = df_sweep.copy()
            # Repro hardening: make Step 11 idempotent.
            # If programme_sweep rows are already present (e.g. from a prior
            # post-processing pass), remove them before appending the current
            # configuration sweep rows so repeated runs converge to the same
            # row count/content.
            if "sweep_type" in _df_ss.columns:
                _df_ss = _df_ss[_df_ss["sweep_type"] != "programme_sweep"].copy()
            _cr = getattr(mission, "cost_rates_GBP", None)

            for _idx, _row in _df_ss.iterrows():
                # System-level parametric CER (existing formula, preserved)
                _tm = float(_row.get("total_mass_kg", 0.0))
                _ci = float(_row.get("complexity_index", 1.0))
                _cer_factor = float((_cr.cer_factor if _cr else None) or 280.0)
                _cer_alpha = float((_cr.cer_alpha if _cr else None) or 0.6)
                _df_ss.at[_idx, "cost_parametric_GBP"] = (
                    _cer_factor * (_tm ** _cer_alpha) * _ci if _tm > 0 else 0.0
                )

                # Subsystem SSCM + analogy CERs
                _manifest = _cr.subsystem_manifest if _cr else None
                if _manifest:
                    _sub_results = compute_sscm_by_subsystem(
                        row=_row.to_dict(),
                        subsystem_manifest=_manifest,
                        cost_rates=_cr.model_dump(),
                    )
                    _hw_cost = sum(r.cer_cost_GBP for r in _sub_results)
                    _wraps_block = _cr.programme_wraps if _cr else None
                    if _wraps_block is not None:
                        _wraps = compute_programme_wraps(_hw_cost, _wraps_block)
                        _df_ss.at[_idx, "cost_sscm_subsystem_GBP"] = _hw_cost + _wraps.total_wrap_GBP
                        _df_ss.at[_idx, "cost_sscm_hardware_GBP"] = _hw_cost
                        _df_ss.at[_idx, "cost_sscm_wraps_GBP"] = _wraps.total_wrap_GBP
                    else:
                        _df_ss.at[_idx, "cost_sscm_subsystem_GBP"] = _hw_cost
                        _df_ss.at[_idx, "cost_sscm_hardware_GBP"] = _hw_cost
                        _df_ss.at[_idx, "cost_sscm_wraps_GBP"] = 0.0

                # Analogy heuristic ($/kg sanity check for reconciliation)
                _analogy_tier = _cr.analogy_tier if _cr else None
                if _analogy_tier and _tm > 0:
                    _fx = float((_cr.fx_usd_to_gbp if _cr else None) or 0.80)
                    _analogy = compute_analogy_heuristic(_tm, _analogy_tier, _fx)
                    _df_ss.at[_idx, "cost_analogy_GBP"] = _analogy.cost_gbp

            # Programme configuration sweep rows
            if mission.programme_configurations and mission.cost_model:
                _nominal_rows = _df_ss[_df_ss.get("is_nominal", _pd.Series([False] * len(_df_ss))) == True]  # noqa: E712
                if len(_nominal_rows) == 0:
                    # Fall back to first feasible row if no is_nominal flag
                    _feasible_rows = _df_ss[_df_ss.get("feasible", _pd.Series([True] * len(_df_ss))) == True]  # noqa: E712
                    _nominal_row = _feasible_rows.iloc[0].to_dict() if len(_feasible_rows) > 0 else _df_ss.iloc[0].to_dict()
                else:
                    _nominal_row = _nominal_rows.iloc[0].to_dict()

                _baseline_manifest = _cr.subsystem_manifest if _cr else None
                _baseline_sscm: list = []
                if _baseline_manifest:
                    _baseline_sscm = compute_sscm_by_subsystem(
                        row=_nominal_row,
                        subsystem_manifest=_baseline_manifest,
                        cost_rates=_cr.model_dump(),
                    )

                _config_results = compute_programme_configs(
                    cost_model=mission.cost_model,
                    programme_configurations=mission.programme_configurations,
                    baseline_sscm_results=_baseline_sscm,
                    baseline_physics=_nominal_row,
                    maut_weights=mission.maut_weights,
                )

                _config_rows = []
                for _cr_item in _config_results:
                    _new_row = dict(_nominal_row)
                    _new_row["sweep_type"] = "programme_sweep"
                    _new_row["axis_name"] = _cr_item.name
                    _new_row["label"] = _cr_item.label
                    _new_row["cost_milestone_overlay_GBP"] = _cr_item.total_config_cost_GBP
                    _new_row["maut_score"] = _cr_item.maut_score
                    _new_row["mission_duration_days"] = float(_cr_item.mission_duration_days)
                    _new_row["nre_total_GBP"] = _cr_item.nre_total_GBP
                    _new_row["is_nominal"] = (_cr_item.name == "baseline")
                    _config_rows.append(_new_row)

                _df_configs = _pd.DataFrame(_config_rows)
                _df_ss = _pd.concat([_df_ss, _df_configs], ignore_index=True)

            # No write here: this is the last producer, and the frame it hands
            # back is what gets published below.
            df_sweep = _df_ss
            module_status["cost_columns"] = "pass"
            print(f"[cost_columns] {len(_df_ss)} rows computed (incl. programme_sweep rows)")
        else:
            module_status["cost_columns"] = "skipped"
            print("[cost_columns] skipped: no solution-space rows")
    except Exception as _exc_cost:  # noqa: BLE001
        print(f"Cost column injection error: {_exc_cost}")
        module_status["cost_columns"] = "error"

    # The single write of outputs/solution_space.parquet (TD-055). Every producer
    # above passes the frame in memory; this is the only step that publishes it.
    publish_solution_space(df_sweep, status)

    run_trade_cost_step(
        mission,
        status,
        solution_space=df_sweep,
    )
    # Step 10: write run_manifest.json (must be last — hashes output files produced by steps 5-9)
    manifest: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mission_yaml_git_hash": _git_hash(),
        "data_file_hashes": {f: _sha256_file(f) for f in DATA_FILES},
        "platform_version": PLATFORM_VERSION,
        "methods": methods,
        "status": module_status,
        "results": results,
    }
    for output_file in [
        "outputs/solution_space.parquet",
        "outputs/monte_carlo.parquet",
        "outputs/trade_study.json",
        "outputs/entry_corridor.json",
        "outputs/requirements.json",
        "outputs/risk_register.json",
        "outputs/visibility.json",                     # Phase 14
        "outputs/groundtrack.json",                    # Phase 14 Option B
        "outputs/visibility_by_inclination.json",      # Phase 14 gap A
        "outputs/groundtrack_by_inclination.json",     # Phase 14 gap A
        "outputs/jacobian_cache.json",                  # Phase 20 / EXPORT-05
    ]:
        if Path(output_file).exists():
            manifest["data_file_hashes"][output_file] = _sha256_file(output_file)
    manifest_path = "outputs/run_manifest.json"
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
    print(f"\nRun manifest written: {manifest_path}")

    # Step 10.7: whiteboard_export.json v4.0 (Phase 20 / EXPORT-04)
    # Consumes the driver_closure_table built by Step 10.6 — no double-build.
    # Phase 24 / Plan 24-06: also threads concept_by_arch_name into
    # assemble_export_v4 so the volume_budget extractor can read each
    # concept's arch_evidence.payload_bay_compatibility + vehicle.payload.
    print("\n--- Export v4.0 ---")
    try:
        from process.export import assemble_export_v4  # noqa: PLC0415

        if driver_closure_table is not None and mr_by_arch:
            # Build concept_by_arch_name as plain dicts keyed by
            # declared architecture key (mirrors the Step 10.4 concept_by_arch
            # lookup but stores model_dump() dicts — _extract_volume_budget
            # reads from a dict, not a Pydantic model).
            concept_by_arch_name: dict[str, Any] = {}
            for _s in scenarios_to_run:
                _arch_v = str(getattr(_s, "architecture", "") or "")
                if _arch_v:
                    try:
                        concept_by_arch_name[_arch_v] = _s.model_dump()
                    except Exception:  # noqa: BLE001  # export must never fail
                        # Fall back to attribute-based access by leaving the
                        # arch out of the dict — _extract_volume_budget will
                        # apply its defensive default.
                        pass
            assemble_export_v4(
                nominal_results=mr_by_arch,
                driver_closure_table=driver_closure_table,
                catalogue_dir=Path("data/catalogue"),
                outputs_dir=Path("outputs"),
                export_path=Path("outputs/whiteboard_export.json"),
                concept_by_arch_name=concept_by_arch_name,
            )
            module_status["export_v4"] = "pass"
            print("[export_v4] whiteboard_export.json v4.0 written")
        else:
            module_status["export_v4"] = "skipped"
            print("[export_v4] skipped: no MissionResults from segment walker")
    except Exception as exc:
        print(f"Export v4.0 error: {exc}")
        module_status["export_v4"] = "error"


if __name__ == "__main__":
    main()
