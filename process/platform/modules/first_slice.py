from __future__ import annotations

import math
import re
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, ClassVar

from analyses.astrodynamics.orbital_decay import (
    combined_bc,
    decay_uncertainty_profile,
    lifetime_estimate_years,
    post_burn_perigee_km,
)
from analyses.comms.comms import link_margin
from schema.analysis_contracts import (
    AnalysisDomain,
    AnalysisFidelity,
    AnalysisModuleSpec,
    AnalysisResultRecord,
    AnalysisStatus,
)
from schema.scenario_model import ScenarioFeature

from process.platform.context import AnalysisContext
from process.platform.types import AnalysisModule


def _blocked(
    *,
    result_id: str,
    module_id: str,
    message: str,
    dependencies: list[str] | None = None,
) -> AnalysisResultRecord:
    return AnalysisResultRecord(
        id=result_id,
        module_id=module_id,
        status=AnalysisStatus.blocked,
        warnings=[message],
        dependencies=dependencies or [],
    )


def _shared_orbit_alt_km(context: AnalysisContext) -> float:
    raw = context.mission.shared.orbit_alt_km
    if hasattr(raw, "value"):
        return float(raw.value)
    return float(raw)


def _platform_option_key(vendor: str | None, model: str | None) -> str:
    vendor_part = (vendor or "").strip()
    model_part = (model or "").strip()
    key = f"{vendor_part}::{model_part}".strip(":")
    key = re.sub(r"\s+", " ", key).strip()
    return key


def _candidate_block_order(features: frozenset[ScenarioFeature]) -> tuple[str, ...]:
    if ScenarioFeature.uses_host_regulated_thermal in features:
        return ("cubesat_platforms",)
    if {
        ScenarioFeature.uses_free_surface_thermal,
        ScenarioFeature.uses_onboard_power,
    }.issubset(features):
        return ("spacecraft_bus_options",)
    return ("spacecraft_bus_options", "cubesat_platforms")


def _select_platform_candidate(context: AnalysisContext) -> tuple[Any | None, str | None]:
    preferred_key_raw = context.run_settings.get("selected_host_platform_key")
    preferred_key = str(preferred_key_raw).strip() if isinstance(preferred_key_raw, str) else ""
    if not preferred_key:
        onboard = context.run_settings.get("onboard_vehicle_capability")
        if isinstance(onboard, dict) and onboard:
            return SimpleNamespace(**onboard), None
        return None, None
    candidate_groups: list[tuple[Any, str]] = []
    for block_name in _candidate_block_order(context.scenario_features):
        entries = getattr(context.mission, block_name, None) or []
        for option in entries:
            candidate_groups.append((option, block_name))

    if preferred_key:
        for option, _block_name in candidate_groups:
            key = _platform_option_key(
                getattr(option, "vendor", None),
                getattr(option, "model", None),
            )
            if key and key == preferred_key:
                return option, key

    return None, None


@dataclass(frozen=True)
class OrbitalLifetimeLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="mission.orbital_lifetime.low",
        domain=AnalysisDomain.mission,
        discipline="orbital_lifetime",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.deorbit_disposal",
            "mission.concept.entry_mass_kg",
            "mission.concept.diameter_m",
            "mission.concept.cd",
            "mission.cubesat_platforms",
            "mission.spacecraft_bus_options",
        ],
        outputs=["mission.orbital_lifetime"],
        assumptions=[
            "Natural-decay start is tied to declared propulsion/disposal capability where available.",
            "Decay uncertainty uses solar-activity and Cd-envelope traces from NRLMSISE-based decay profile.",
            "Declared vehicle or external-platform geometry is preferred for ballistic coefficient where available.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "mission.orbital_lifetime"
        try:
            deorbit = context.result_store.get("mission.deorbit_disposal")
            deorbit_values = deorbit.values if deorbit is not None else {}

            h_a_km = (
                float(deorbit_values.get("selected_orbit_altitude_km"))
                if deorbit_values.get("selected_orbit_altitude_km") is not None
                else _shared_orbit_alt_km(context)
            )
            mass_kg = float(context.concept.entry_mass_kg)
            diameter_m = float(context.concept.diameter_m)
            cd = float(context.concept.cd)
            area_m2 = math.pi * (diameter_m / 2.0) ** 2
            if h_a_km <= 0.0 or mass_kg <= 0.0 or area_m2 <= 0.0 or cd <= 0.0:
                return _blocked(
                    result_id=result_id,
                    module_id=self.spec.id,
                    message="orbital lifetime inputs must be positive",
                )

            platform_option, selected_platform_key = _select_platform_candidate(context)
            platform_dry_mass_kg = (
                float(getattr(platform_option, "dry_mass_kg"))
                if platform_option is not None and getattr(platform_option, "dry_mass_kg", None) is not None
                else None
            )
            platform_form_factor = (
                str(getattr(platform_option, "form_factor"))
                if platform_option is not None and getattr(platform_option, "form_factor", None)
                else None
            )
            platform_isp_s = (
                float(getattr(platform_option, "isp_s"))
                if platform_option is not None and getattr(platform_option, "isp_s", None) is not None
                else None
            )
            platform_max_prop_kg = (
                float(getattr(platform_option, "max_prop_kg"))
                if platform_option is not None and getattr(platform_option, "max_prop_kg", None) is not None
                else None
            )
            platform_prop_system = (
                str(getattr(platform_option, "prop_system"))
                if platform_option is not None and getattr(platform_option, "prop_system", None)
                else None
            )
            platform_thrust_n = (
                float(getattr(platform_option, "thrust_N"))
                if platform_option is not None and getattr(platform_option, "thrust_N", None) is not None
                else None
            )

            if (
                platform_dry_mass_kg is not None
                and platform_dry_mass_kg > 0.0
                and platform_form_factor
            ):
                bc_kg_m2 = combined_bc(mass_kg, platform_dry_mass_kg, platform_form_factor)
            else:
                bc_kg_m2 = mass_kg / (cd * area_m2)

            host_dv_ms = (
                float(deorbit_values.get("host_platform_delta_v_capacity_ms"))
                if deorbit_values.get("host_platform_delta_v_capacity_ms") is not None
                else 0.0
            )
            h_p_km = post_burn_perigee_km(h_a_km, host_dv_ms) if host_dv_ms > 0.0 else h_a_km
            h_p_km = max(80.0, min(h_p_km, h_a_km))

            decay_payload = decay_uncertainty_profile(
                orbit_alt_km=h_a_km,
                fallback_h_a_km=h_a_km,
                fallback_h_p_km=h_p_km,
                ballistic_coefficient_kg_m2=bc_kg_m2,
                cd_baseline=cd,
                payload_mass_kg=mass_kg,
                diameter_m=diameter_m,
                platform_isp_s=platform_isp_s,
                platform_max_prop_kg=platform_max_prop_kg,
                platform_dry_mass_kg=platform_dry_mass_kg,
                platform_prop_system=platform_prop_system,
                platform_thrust_n=platform_thrust_n,
                selected_platform_vendor=(
                    str(getattr(platform_option, "vendor"))
                    if platform_option is not None and getattr(platform_option, "vendor", None)
                    else None
                ),
                selected_platform_model=(
                    str(getattr(platform_option, "model"))
                    if platform_option is not None and getattr(platform_option, "model", None)
                    else None
                ),
            )
            solar = decay_payload.get("solar") if isinstance(decay_payload, dict) else None
            solar_max_yr = (
                float((solar.get("max") or {}).get("time_years", [0.0])[-1])
                if isinstance(solar, dict) and (solar.get("max") or {}).get("time_years")
                else None
            )
            solar_min_yr = (
                float((solar.get("min") or {}).get("time_years", [0.0])[-1])
                if isinstance(solar, dict) and (solar.get("min") or {}).get("time_years")
                else None
            )
            if solar_max_yr is None or solar_min_yr is None:
                solar_max_yr, solar_min_yr = lifetime_estimate_years(h_p_km, h_a_km, bc_kg_m2)
        except (AttributeError, TypeError, ValueError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"orbital lifetime inputs unavailable: {exc}",
            )

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid,
            values={
                "h_p_km": h_p_km,
                "h_a_km": h_a_km,
                "ballistic_coefficient_kg_m2": bc_kg_m2,
                "lifetime_solar_max_yr": solar_max_yr,
                "lifetime_solar_min_yr": solar_min_yr,
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
                "propulsion_theoretical_dv_ms": host_dv_ms if host_dv_ms > 0.0 else None,
                **(
                    {"host_theoretical_dv_ms": host_dv_ms if host_dv_ms > 0.0 else None}
                    if selected_platform_key
                    else {}
                ),
                "decay_execution_model": (
                    str(decay_payload.get("execution_model"))
                    if isinstance(decay_payload, dict)
                    else None
                ),
            },
            units={
                "h_p_km": "km",
                "h_a_km": "km",
                "ballistic_coefficient_kg_m2": "kg/m^2",
                "lifetime_solar_max_yr": "yr",
                "lifetime_solar_min_yr": "yr",
            },
            assumptions=list(self.spec.assumptions),
            provenance={
                "mission_path": str(context.mission_path),
                "concept": context.concept.name,
                "architecture": context.architecture,
                "source_functions": [
                    "analyses.astrodynamics.orbital_decay.decay_uncertainty_profile",
                    "analyses.astrodynamics.orbital_decay.lifetime_estimate_years",
                ],
            },
        )


@dataclass(frozen=True)
class CommsLinkMarginLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="system.comms_link_margin.low",
        domain=AnalysisDomain.system,
        discipline="comms_link_margin",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=[
            "mission.concept.subsystems.comms_link_type",
            "data/comms_components.yaml",
            "data/ground_stations.yaml",
            "mission.cubesat_platforms",
            "mission.spacecraft_bus_options",
        ],
        outputs=["system.comms_link_margin"],
        assumptions=[
            "Uses zenith range approximation equal to the selected platform orbit altitude when declared.",
            "Selected platform RF allocation is preferred; the component catalogue is an explicit fallback.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:
        return context.concept.subsystems is not None

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "system.comms_link_margin"
        subsystems = context.concept.subsystems
        if subsystems is None:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="selected concept has no subsystems block",
            )
        try:
            platform_option, selected_platform_key = _select_platform_candidate(context)
            onorbit_comms_raw = (
                getattr(platform_option, "onorbit_comms", None) if platform_option is not None else None
            )
            onorbit_comms = (
                dict(onorbit_comms_raw) if isinstance(onorbit_comms_raw, dict) else {}
            )
            link_type = str(
                onorbit_comms.get("bus_link_type") or subsystems.comms_link_type
            ).lower().replace("-", "")
            comms, comms_source = context.catalogue.comms_entry(link_type)
            band = "UHF" if link_type == "uhf" else "S-band"
            station, station_source = context.catalogue.first_ground_station(band=band)
            h_km = float(
                getattr(platform_option, "orbit_alt_km", None)
                or _shared_orbit_alt_km(context)
            )
            tx_range = comms.get("tx_power_W_range", [1.0])
            fallback_tx_power_w = float(max(tx_range)) if isinstance(tx_range, list) else 1.0
            tx_power_w = float(onorbit_comms.get("tx_power_W") or fallback_tx_power_w)
            tx_gain_dbi = float(onorbit_comms.get("tx_gain_dBi") or comms.get("tx_gain_dBi", 0.0))
            eirp_dbw = 10.0 * math.log10(tx_power_w) + tx_gain_dbi
            fallback_gt_db_k = float(station.get("ground_gain_dBi", 0.0)) - 10.0 * math.log10(
                float(station.get("noise_temp_K", 290.0))
            )
            gt_db_k = float(onorbit_comms.get("gs_gt_dB_K") or fallback_gt_db_k)
            data_rate_kbps = 9.6
            payload = context.concept.vehicle.payload if context.concept.vehicle else None
            if payload and payload.science_data_rate_kbps:
                data_rate_kbps = float(payload.science_data_rate_kbps)
            frequency_mhz = float(
                onorbit_comms.get("freq_MHz") or comms.get("freq_MHz", 437.0)
            )
            free_space_path_loss_db = 20.0 * math.log10(
                4.0
                * math.pi
                * (h_km * 1000.0)
                * (frequency_mhz * 1.0e6)
                / 2.99792458e8
            )
            eb_n0_required_db = 10.0
            implementation_margin_db = 3.0
            margin_db = link_margin(
                freq_MHz=frequency_mhz,
                range_km=h_km,
                eirp_dBW=eirp_dbw,
                gt_dB_K=gt_db_k,
                data_rate_bps=data_rate_kbps * 1000.0,
            )
            achieved_eb_n0_db = margin_db + eb_n0_required_db + implementation_margin_db
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message=f"comms link-margin inputs unavailable: {exc}",
            )

        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid,
            values={
                "link_type": link_type,
                "frequency_MHz": frequency_mhz,
                "range_km": h_km,
                "tx_power_W": tx_power_w,
                "tx_gain_dBi": tx_gain_dbi,
                "eirp_dBW": eirp_dbw,
                "free_space_path_loss_dB": free_space_path_loss_db,
                "gt_dB_K": gt_db_k,
                "data_rate_kbps": data_rate_kbps,
                "achieved_eb_n0_dB": achieved_eb_n0_db,
                "required_eb_n0_dB": eb_n0_required_db,
                "implementation_margin_dB": implementation_margin_db,
                "margin_dB": margin_db,
                "closed": margin_db >= 0.0,
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
            },
            units={
                "frequency_MHz": "MHz",
                "range_km": "km",
                "tx_power_W": "W",
                "tx_gain_dBi": "dBi",
                "eirp_dBW": "dBW",
                "free_space_path_loss_dB": "dB",
                "gt_dB_K": "dB/K",
                "data_rate_kbps": "kbps",
                "achieved_eb_n0_dB": "dB",
                "required_eb_n0_dB": "dB",
                "implementation_margin_dB": "dB",
                "margin_dB": "dB",
            },
            assumptions=list(self.spec.assumptions),
            provenance={
                "comms_source": comms_source,
                "ground_station_source": station_source,
                "ground_station": station.get("name"),
                **(
                    {"selected_host_platform_key": selected_platform_key}
                    if selected_platform_key
                    else {}
                ),
                "rf_basis": "selected_platform.onorbit_comms" if onorbit_comms else "component_catalogue_fallback",
                "source_function": "analyses.comms.comms.link_margin",
            },
        )


@dataclass(frozen=True)
class DebrisLifetimeLow:
    spec: ClassVar[AnalysisModuleSpec] = AnalysisModuleSpec(
        id="regulatory.debris_lifetime.low",
        domain=AnalysisDomain.regulatory,
        discipline="debris_lifetime",
        fidelity=AnalysisFidelity.low,
        version="1.0",
        inputs=["mission.orbital_lifetime"],
        outputs=["regulatory.debris_lifetime"],
        assumptions=[
            "First-slice closure uses the conservative solar-min lifetime against a 25-year threshold.",
        ],
        capabilities={"sampling": False, "local_sensitivity": False, "global_sensitivity": False},
    )

    def applies_to(self, context: AnalysisContext) -> bool:  # noqa: ARG002
        return True

    def evaluate(self, context: AnalysisContext) -> AnalysisResultRecord:
        result_id = "regulatory.debris_lifetime"
        dependency_id = "mission.orbital_lifetime"
        lifetime = context.result_store.get(dependency_id)
        if lifetime is None:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="mission orbital lifetime result is required before debris lifetime closure",
                dependencies=[dependency_id],
            )
        if lifetime.status != AnalysisStatus.valid:
            return _blocked(
                result_id=result_id,
                module_id=self.spec.id,
                message="mission orbital lifetime result is not valid",
                dependencies=[dependency_id],
            )
        threshold_yr = 25.0
        lifetime_yr = float(lifetime.values.get("lifetime_solar_min_yr", 0.0))
        closed = lifetime_yr <= threshold_yr
        return AnalysisResultRecord(
            id=result_id,
            module_id=self.spec.id,
            status=AnalysisStatus.valid if closed else AnalysisStatus.warning,
            values={
                "lifetime_solar_min_yr": lifetime_yr,
                "threshold_yr": threshold_yr,
                "closed": closed,
                "margin_yr": threshold_yr - lifetime_yr,
            },
            units={
                "lifetime_solar_min_yr": "yr",
                "threshold_yr": "yr",
                "margin_yr": "yr",
            },
            warnings=[] if closed else ["solar-min lifetime exceeds the 25-year debris threshold"],
            assumptions=list(self.spec.assumptions),
            provenance={
                "threshold_source": "platform first-slice debris mitigation threshold",
                "upstream_module": lifetime.module_id,
            },
            dependencies=[dependency_id],
        )


def first_slice_modules() -> list[AnalysisModule]:
    return [
        OrbitalLifetimeLow(),
        CommsLinkMarginLow(),
        DebrisLifetimeLow(),
    ]
