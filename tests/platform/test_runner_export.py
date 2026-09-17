from __future__ import annotations

from pathlib import Path

import pytest

from analyses.astrodynamics.reentry_control_profile import derive_reentry_control_profile
from analyses.thermal_orbital import default_biology_setpoint_K
from process.platform.export import (
    assemble_platform_canonical_export,
    assemble_platform_export,
)
from process.platform.modules.domain_modules import (
    _candidate_block_order as domain_candidate_block_order,
)
from process.platform.modules.domain_modules import (
    _deorbit_isp_s,
    _integrated_vehicle_power_modes,
    _requires_host_platform,
    _supports_free_surface_sweep,
    _supports_host_conductance_sweep,
)
from process.platform.modules.first_slice import _candidate_block_order as first_slice_candidate_block_order
from process.platform.registry import AnalysisRegistry
from process.platform.runner import (
    PlatformRunner,
    _apply_propulsion_capability,
    _load_parameter_catalogue,
    _normalise_propulsion_selection,
)
from schema.analysis_contracts import (
    AnalysisDomain,
    AnalysisFidelity,
    AnalysisModuleSpec,
    AnalysisResultRecord,
    AnalysisStatus,
    ScenarioFeature,
)


def test_platform_runner_first_slice_result_dependencies() -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )

    lifetime = store.require("mission.orbital_lifetime")
    comms = store.require("system.comms_link_margin")
    debris = store.require("regulatory.debris_lifetime")

    assert lifetime.status is AnalysisStatus.valid
    assert comms.status in {AnalysisStatus.valid, AnalysisStatus.warning}
    assert debris.dependencies == ["mission.orbital_lifetime"]
    assert "mission.orbital_lifetime.low" in store.run_metadata["executed_modules"]
    assert store.run_metadata["selected_scenario_features"] == [
        ScenarioFeature.uses_free_surface_thermal.value,
        ScenarioFeature.uses_host_regulated_thermal.value,
    ]
    assert store.run_metadata["run_context"]["kind"] == "active_workspace"
    assert store.run_metadata["run_context"]["scenario_key"] == "hosted_reentry"
    assert store.run_metadata["run_context"]["scenario_configuration"] == "data_only"
    assert store.run_metadata["workspace_selection"] == {
        "scenario_slug": "hosted_reentry",
        "scenario_configuration": "data_only",
        "selected_host_platform_key": "AAC Clyde Space::EPIC 6U + PM200",
    }
    assert store.run_metadata["scenario_parameter_controls"] == [
        {
            "id": "platform_key",
            "label": "CubeSat Platform",
            "surface": "workspace",
            "selection_field": "selected_host_platform_key",
            "option_source": "mission.cubesat_platforms",
            "default_value": "AAC Clyde Space::EPIC 6U + PM200",
            "option_labels": {},
        }
    ]


def test_irv_propulsion_catalogue_selection_updates_onboard_capability() -> None:
    basis, options = _load_parameter_catalogue(
        mission_path=Path("MISSION.yaml"),
        option_source="data/catalogue/propulsion/integrated_return_vehicle.yaml#options",
    )
    assert len(options) == 4
    selected_key, selected = _normalise_propulsion_selection(
        requested_key="enpulsion_nexus_dual",
        default_key="dawn_sd70",
        options=options,
    )
    capability = _apply_propulsion_capability(
        onboard_capability={"onorbit_comms": {}},
        mission_basis=basis,
        option=selected,
    )

    assert selected_key == "enpulsion_nexus_dual"
    assert capability["selected_propulsion_system_key"] == selected_key
    assert capability["thrust_N"] == pytest.approx(0.0035)
    assert capability["max_prop_kg"] == pytest.approx(2.6)
    assert capability["avg_power_W"] == pytest.approx(750.0)
    assert capability["max_payload_mass_kg"] == pytest.approx(40.0)
    assert capability["total_mass_limit_kg"] == pytest.approx(200.0)
    assert capability["onorbit_comms"]["contact_windows_per_day"] == pytest.approx(4.0)


def test_irv_whole_vehicle_power_modes_distinguish_average_peak_and_open_propulsion() -> None:
    rows, average_w, peak_w, safe_w, _, source = _integrated_vehicle_power_modes(
        propulsion_power_w=None,
        propulsion_burn_duration_s=600.0,
        mission_duration_h=183.0 * 24.0,
    )
    modes = {row["mode_id"]: row for row in rows}

    assert modes["nominal_science"]["average_w"] == pytest.approx(375.0)
    assert modes["nominal_science"]["peak_w"] == pytest.approx(575.0)
    assert modes["comms_pass"]["average_w"] == pytest.approx(415.0)
    assert modes["comms_pass"]["peak_w"] == pytest.approx(650.0)
    assert modes["deorbit_propulsion"]["average_w"] is None
    assert modes["deorbit_propulsion"]["peak_w"] is None
    assert modes["deorbit_propulsion"]["concern"] == "selected propulsion firing power is unsourced"
    assert average_w > 300.0
    assert peak_w == pytest.approx(650.0)
    assert safe_w == pytest.approx(135.0)
    assert "Phase-A IRV EPS" in source


def test_irv_propulsion_selection_propagates_to_mission_system_and_safety() -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {
            "scenario_slug": "integrated_return_vehicle",
            "scenario_configuration": "replaceable_tps",
            "selected_propulsion_system_key": "enpulsion_nexus_dual",
        },
    )

    assert store.run_metadata["selected_propulsion_system_key"] == "enpulsion_nexus_dual"
    assert len(store.run_metadata["available_propulsion_systems"]) == 4
    deorbit = store.require("mission.deorbit_disposal")
    mass = store.require("system.mass_budget")
    power = store.require("system.power_budget")
    dispersion = store.require("safety.reentry_dispersion")
    targeting = store.require("mission.recovery_targeting")
    mass_fraction = store.require("system.return_vehicle_mass_fraction")
    survivability = store.require("system.return_vehicle_subsystem_survivability")
    guidance_targeting = store.require("safety.return_vehicle_guidance_targeting")
    science_return = store.require("system.science_return")

    assert deorbit.values["selected_propulsion_system_key"] == "enpulsion_nexus_dual"
    assert deorbit.values["propulsion_thrust_N"] == pytest.approx(0.0035)
    assert deorbit.values["deorbit_execution_model"] == "continuous_low_thrust_spiral"
    assert mass.values["entry_mass_kg"] == pytest.approx(200.0)
    assert mass.values["payload_mass_allocation_kg"] == pytest.approx(40.0)
    assert mass.values["selected_propulsion_system_wet_mass_kg"] == pytest.approx(9.8)
    assert power.values["selected_propulsion_system_key"] == "enpulsion_nexus_dual"
    power_modes = {row["mode_id"]: row for row in power.values["power_modes"]}
    assert power_modes["nominal_science"]["average_w"] == pytest.approx(375.0)
    assert power_modes["nominal_science"]["peak_w"] == pytest.approx(575.0)
    assert power_modes["comms_pass"]["average_w"] == pytest.approx(415.0)
    assert power_modes["comms_pass"]["peak_w"] == pytest.approx(650.0)
    assert power_modes["deorbit_propulsion"]["propulsion_w"] == pytest.approx(300.0)
    assert power_modes["deorbit_propulsion"]["average_w"] == pytest.approx(580.0)
    assert power_modes["deorbit_propulsion"]["peak_w"] == pytest.approx(730.0)
    assert power.values["peak_W"] == pytest.approx(730.0)
    assert science_return.values["mission_duration_days"] == pytest.approx(183.0)
    assert science_return.values["contact_windows_per_day"] == pytest.approx(4.0)
    assert science_return.values["storage_capacity_gb"] == pytest.approx(32.0)
    assert dispersion.dependencies == ["mission.deorbit_disposal"]
    assert dispersion.values["reentry_control_regime"] == deorbit.values["reentry_control_regime"]
    assert dispersion.values["fpa_sigma_deg"] == pytest.approx(deorbit.values["dispersion_fpa_sigma_deg"])
    assert targeting.status is AnalysisStatus.warning
    assert targeting.values["zone_id"] == "azores_maritime_recovery_zone"
    assert targeting.values["selected_launch_vehicle"] == "Falcon 9 Transporter"
    assert targeting.values["selected_orbit_altitude_km"] == pytest.approx(525.0)
    assert targeting.values["selected_orbit_inclination_deg"] == pytest.approx(97.5)
    assert targeting.values["plane_access"] is True
    assert targeting.values["containment_probability"] == pytest.approx(0.1222222222)
    assert targeting.values["targeting_closed"] is False
    assert mass_fraction.status is AnalysisStatus.warning
    assert mass_fraction.values["screening_only"] is True
    assert mass_fraction.values["payload_mass_fraction"] == pytest.approx(0.2503128911)
    assert survivability.status is AnalysisStatus.warning
    assert survivability.values["required_subsystem_count"] >= 10
    assert all(row["screening_status"] == "warning" for row in survivability.values["required_subsystems"])
    assert guidance_targeting.status is AnalysisStatus.warning
    assert guidance_targeting.values["guidance_authority_open"] is True
    assert targeting.values["missing_launch_state_fields"] == [
        "RAAN",
        "epoch",
        "argument_of_latitude",
    ]


def test_platform_runner_emits_full_execution_profile_timings(tmp_path: Path) -> None:
    class _DummyModule:
        spec = AnalysisModuleSpec(
            id="mission.dummy.low",
            domain=AnalysisDomain.mission,
            discipline="test",
            fidelity=AnalysisFidelity.low,
            version="1.0",
            inputs=[],
            outputs=["mission.dummy"],
            assumptions=[],
            capabilities={},
        )

        def applies_to(self, context: object) -> bool:
            return True

        def evaluate(self, context: object) -> AnalysisResultRecord:
            return AnalysisResultRecord(
                id="mission.dummy",
                module_id=self.spec.id,
                status=AnalysisStatus.valid,
                values={"ok": True},
            )

    stack_path = tmp_path / "stack.yaml"
    stack_path.write_text("schema_version: '1.0'\nname: test\nmodules:\n  mission:\n    dummy: mission.dummy.low\n")
    runner = PlatformRunner(
        registry=AnalysisRegistry([_DummyModule()]),
        enforce_claim_coverage=False,
    )
    store = runner.run(
        Path("MISSION.yaml"), stack_path, {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"}
    )

    profile = store.run_metadata.get("execution_profile")
    assert isinstance(profile, dict)
    module_count = int(profile.get("module_count") or 0)
    module_timings = profile.get("module_timings")
    top_modules = profile.get("top_modules")
    assert isinstance(module_timings, list)
    assert isinstance(top_modules, list)
    assert len(module_timings) == module_count
    assert len(top_modules) <= len(module_timings)
    assert all(isinstance(row.get("module_id"), str) for row in module_timings if isinstance(row, dict))


def test_platform_runner_resolves_explicit_scenario_without_legacy_selection_match(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    stack_path.write_text("schema_version: '1.0'\nname: test\nmodules: {}\n")

    store = PlatformRunner(
        registry=AnalysisRegistry([]),
        enforce_claim_coverage=False,
    ).run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "upper_stage_entry_demo",
            "scenario_configuration": "nominal",
        },
    )

    assert store.run_metadata["selected_scenario"] == {
        "slug": "upper_stage_entry_demo",
        "configuration": "nominal",
    }
    assert store.run_metadata["selected_concept"] == "Upper-stage Demonstrator"
    assert "selected_architecture" not in store.run_metadata
    assert store.run_metadata["scenario_parameter_controls"] == []


def test_platform_runner_marks_modules_missing_declared_features_not_applicable(tmp_path: Path) -> None:
    class _FeatureModule:
        spec = AnalysisModuleSpec(
            id="mission.feature_gate.low",
            domain=AnalysisDomain.mission,
            discipline="test",
            fidelity=AnalysisFidelity.low,
            version="1.0",
            outputs=["mission.feature_gate"],
            requires_features={ScenarioFeature.has_entry},
        )

        def applies_to(self, context: object) -> bool:
            raise AssertionError("feature gate must run before applies_to")

        def evaluate(self, context: object) -> AnalysisResultRecord:
            raise AssertionError("feature gate must run before evaluate")

    stack_path = tmp_path / "stack.yaml"
    stack_path.write_text(
        "schema_version: '1.0'\nname: test\nmodules:\n  mission:\n    feature: mission.feature_gate.low\n"
    )
    store = PlatformRunner(
        registry=AnalysisRegistry([_FeatureModule()]),
        enforce_claim_coverage=False,
    ).run(Path("MISSION.yaml"), stack_path, {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"})

    record = store.require("mission.feature_gate")
    assert record.status is AnalysisStatus.not_applicable
    assert record.warnings == ["missing scenario features: has_entry"]


@pytest.mark.parametrize(
    ("features", "expected"),
    [
        (frozenset({ScenarioFeature.uses_host_regulated_thermal}), ("cubesat_platforms",)),
        (
            frozenset(
                {
                    ScenarioFeature.uses_free_surface_thermal,
                    ScenarioFeature.uses_onboard_power,
                }
            ),
            ("spacecraft_bus_options",),
        ),
        (frozenset({ScenarioFeature.uses_provider_supplied_service}), ("spacecraft_bus_options", "cubesat_platforms")),
    ],
)
def test_platform_candidate_selection_uses_features(
    features: frozenset[ScenarioFeature], expected: tuple[str, ...]
) -> None:
    assert first_slice_candidate_block_order(features) == expected
    assert domain_candidate_block_order(features) == expected


def test_deorbit_isp_uses_provider_service_feature() -> None:
    assert _deorbit_isp_s(frozenset({ScenarioFeature.uses_provider_supplied_service})) is None
    assert _deorbit_isp_s(frozenset(), 317.0) == 317.0


def test_thermal_sensitivity_gates_use_thermal_boundary_features() -> None:
    assert _supports_host_conductance_sweep(frozenset({ScenarioFeature.uses_host_regulated_thermal}))
    assert not _supports_host_conductance_sweep(frozenset())
    assert _supports_free_surface_sweep(
        frozenset({ScenarioFeature.uses_free_surface_thermal}),
        "analytic_orbital_flux",
    )
    assert not _supports_free_surface_sweep(frozenset({ScenarioFeature.uses_free_surface_thermal}), "asserted_profile")
    assert _requires_host_platform(frozenset({ScenarioFeature.uses_host_regulated_thermal}))
    assert not _requires_host_platform(frozenset({ScenarioFeature.uses_free_surface_thermal}))


def test_reentry_control_regime_uses_scenario_features() -> None:
    common = {
        "base_entry_fpa_deg": -1.8,
        "deorbit_execution_model": None,
        "required_delta_v_ms": 100.0,
        "host_delta_v_capacity_ms": 150.0,
        "burn_duration_per_maneuver_s": None,
        "spiral_duration_days": None,
    }
    assert (
        derive_reentry_control_profile(
            features=frozenset({ScenarioFeature.uses_provider_supplied_service}), **common
        ).regime
        == "passive_stage_ride"
    )
    assert (
        derive_reentry_control_profile(
            features=frozenset({ScenarioFeature.uses_host_regulated_thermal}), **common
        ).regime
        == "host_assisted"
    )
    assert (
        derive_reentry_control_profile(
            features=frozenset({ScenarioFeature.uses_free_surface_thermal, ScenarioFeature.uses_onboard_power}),
            **common,
        ).regime
        == "precision_controlled"
    )


def test_platform_runner_default_stack_produces_representative_domains() -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )

    visibility = store.require("mission.visibility_contact_windows")
    assert visibility.status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
    }
    assert visibility.values["sample_basis"] == "analysis_sample"
    assert visibility.units["best_total_contact_min"] == "min/sample"
    assert visibility.units["station_summaries.*.total_contact_min"] == "min/sample"
    assert store.require("mission.entry_trajectory").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
    }
    assert store.require("mission.entry_corridor").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
    }
    assert store.require("mission.deorbit_disposal").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
    }
    assert store.require("system.power_budget").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
    }
    assert store.require("system.mass_budget").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
    }
    assert store.require("system.science_return").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
        AnalysisStatus.blocked,
    }
    assert store.require("system.payload_thermal_control").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
        AnalysisStatus.not_applicable,
        AnalysisStatus.blocked,
    }
    assert store.require("regulatory.operator_licensing_posture").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
    }
    assert store.require("regulatory.spectrum_posture").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
        AnalysisStatus.not_applicable,
    }
    assert store.require("safety.expected_casualty_ec").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
        AnalysisStatus.not_applicable,
    }
    assert store.require("safety.reentry_dispersion").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
        AnalysisStatus.blocked,
    }
    assert store.require("programme.cost_topdown").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
        AnalysisStatus.blocked,
    }
    assert store.require("programme.schedule_critical_path").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
    }
    assert store.require("programme.risk_gate_readiness").status in {
        AnalysisStatus.valid,
        AnalysisStatus.warning,
        AnalysisStatus.not_run,
    }


def test_payload_thermal_control_sources_biology_limits_from_requirement_envelope() -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )

    thermal = store.require("system.payload_thermal_control")
    limits_source = str(thermal.values.get("biology_limits_source") or "")
    hot_limit_k = float(thermal.values.get("biology_hot_limit_K") or 0.0)
    heater_setpoint_k = float(thermal.values.get("heater_setpoint_K") or default_biology_setpoint_K())

    assert "requirement_envelope.science_quality" in limits_source
    assert "temperature_limits_K" not in limits_source
    assert heater_setpoint_k == pytest.approx(default_biology_setpoint_K(), abs=1e-9)
    assert hot_limit_k >= heater_setpoint_k


def test_deorbit_disposal_contains_manoeuvre_level_authority_metrics() -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "selected_host_platform_key": "EnduroSat::8U Platform + IFM Nano",
        },
    )

    deorbit = store.require("mission.deorbit_disposal")
    assert deorbit.status in {AnalysisStatus.valid, AnalysisStatus.warning}
    assert "delta_v_per_maneuver_ms" in deorbit.values
    assert "thrust_per_maneuver_mN" in deorbit.values
    assert "power_per_maneuver_W" in deorbit.values
    assert "total_impulse_per_maneuver_Ns" in deorbit.values
    assert "total_impulse_Ns" in deorbit.values
    assert "host_platform_delta_v_capacity_ms" in deorbit.values
    assert deorbit.values.get("selected_host_platform_key") == ("EnduroSat::8U Platform + IFM Nano")
    assert deorbit.values.get("deorbit_execution_model") == "continuous_low_thrust_spiral"
    assert float(deorbit.values.get("spiral_duration_days") or 0.0) > 0.0


def test_deorbit_disposal_impulsive_vs_continuous_host_models() -> None:
    spiral_store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "selected_host_platform_key": "EnduroSat::8U Platform + IFM Nano",
        },
    )
    impulsive_store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "selected_host_platform_key": "AAC Clyde Space::EPIC 6U + PM200",
        },
    )

    spiral = spiral_store.require("mission.deorbit_disposal")
    impulsive = impulsive_store.require("mission.deorbit_disposal")

    assert spiral.values.get("deorbit_execution_model") == "continuous_low_thrust_spiral"
    assert float(spiral.values.get("spiral_duration_days") or 0.0) > 0.0
    assert impulsive.values.get("deorbit_execution_model") == "impulsive_burn"
    assert impulsive.values.get("spiral_duration_days") is None


def test_selected_platform_propagates_across_system_mission_and_programme(
    tmp_path: Path,
) -> None:
    stack_path = tmp_path / "parameter-propagation.yaml"
    stack_path.write_text(
        "schema_version: '1.0'\n"
        "name: parameter-propagation\n"
        "modules:\n"
        "  mission:\n"
        "    deorbit_disposal: mission.deorbit_disposal.low\n"
        "    orbital_lifetime: mission.orbital_lifetime.low\n"
        "    visibility_contact_windows: mission.visibility_contact_windows.low\n"
        "  system:\n"
        "    comms_link_margin: system.comms_link_margin.low\n"
        "    science_return: system.science_return.low\n"
        "    payload_thermal_control: system.payload_thermal_control.low\n"
        "    power_budget: system.power_budget.low\n"
        "    mass_budget: system.mass_budget.low\n"
        "  programme:\n"
        "    cost_topdown: programme.cost_topdown.low\n"
        "    schedule_critical_path: programme.schedule_critical_path.low\n"
    )
    runner = PlatformRunner()
    aac = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "selected_host_platform_key": "AAC Clyde Space::EPIC 6U + PM200",
        },
    )
    sstl = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "selected_host_platform_key": "SSTL::SSTL-Cube 8U",
        },
    )

    assert (
        aac.require("mission.deorbit_disposal").values["host_platform_isp_s"]
        != (sstl.require("mission.deorbit_disposal").values["host_platform_isp_s"])
    )
    assert (
        aac.require("mission.orbital_lifetime").values["lifetime_solar_min_yr"]
        != (sstl.require("mission.orbital_lifetime").values["lifetime_solar_min_yr"])
    )
    assert (
        aac.require("system.comms_link_margin").values["margin_dB"]
        != (sstl.require("system.comms_link_margin").values["margin_dB"])
    )
    assert (
        aac.require("system.science_return").values["downlink_rate_kbps"]
        != (sstl.require("system.science_return").values["downlink_rate_kbps"])
    )
    assert aac.require("system.power_budget").values["kit_power_budget_W"] == 15.0
    assert sstl.require("system.power_budget").values["kit_power_budget_W"] == 25.0
    assert aac.require("system.mass_budget").values["host_payload_mass_margin_kg"] == 0.5
    assert sstl.require("system.mass_budget").values["host_payload_mass_margin_kg"] == 1.5
    assert (
        aac.require("programme.cost_topdown").values["selected_platform_integration_cost_GBP"]
        != sstl.require("programme.cost_topdown").values["selected_platform_integration_cost_GBP"]
    )
    assert (
        aac.require("programme.schedule_critical_path").values["selected_platform_integration_weeks"]
        != sstl.require("programme.schedule_critical_path").values["selected_platform_integration_weeks"]
    )


def test_bus_selection_replaces_native_carrier_state(tmp_path: Path) -> None:
    stack_path = tmp_path / "bus-state.yaml"
    stack_path.write_text(
        "schema_version: '1.0'\nname: bus-state\nmodules:\n  system:\n    mass_budget: system.mass_budget.low\n"
    )
    runner = PlatformRunner()
    ossie = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "bus_capsule_return",
            "scenario_configuration": "pioneer",
            "selected_host_platform_key": "Open Cosmos::Ossie Bus",
        },
    )
    mira = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "bus_capsule_return",
            "scenario_configuration": "pioneer",
            "selected_host_platform_key": "Impulse Space::Mira",
        },
    )

    ossie_handover = ossie.require("scenario.bus_capsule_return.dimensioned_separation").values
    mira_handover = mira.require("scenario.bus_capsule_return.dimensioned_separation").values
    assert ossie_handover["selected_host_platform_key"] == "Open Cosmos::Ossie Bus"
    assert mira_handover["selected_host_platform_key"] == "Impulse Space::Mira"
    assert ossie_handover["bus_mass_kg"] == 40.0
    assert mira_handover["bus_mass_kg"] == 300.0


def test_tps_operations_strategy_propagates_to_programme_cost_and_schedule(
    tmp_path: Path,
) -> None:
    stack_path = tmp_path / "reuse-programme.yaml"
    stack_path.write_text(
        "schema_version: '1.0'\n"
        "name: reuse-programme\n"
        "modules:\n"
        "  programme:\n"
        "    cost_topdown: programme.cost_topdown.low\n"
        "    schedule_critical_path: programme.schedule_critical_path.low\n"
    )
    runner = PlatformRunner()
    replaceable = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "integrated_return_vehicle",
            "scenario_configuration": "replaceable_tps",
        },
    )
    reusable = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "integrated_return_vehicle",
            "scenario_configuration": "reusable_tps",
        },
    )

    assert (
        replaceable.require("programme.cost_topdown").values["tps_operations_cost_per_flight_GBP"]
        != reusable.require("programme.cost_topdown").values["tps_operations_cost_per_flight_GBP"]
    )
    assert (
        replaceable.require("programme.schedule_critical_path").values["tps_refurbishment_weeks"]
        != reusable.require("programme.schedule_critical_path").values["tps_refurbishment_weeks"]
    )


def test_integrated_return_vehicle_rejects_external_host_selection(tmp_path: Path) -> None:
    stack_path = tmp_path / "integrated-minimal.yaml"
    stack_path.write_text(
        "schema_version: '1.0'\n"
        "name: integrated-minimal\n"
        "modules:\n"
        "  mission:\n"
        "    deorbit_disposal: mission.deorbit_disposal.low\n"
        "  system:\n"
        "    comms_link_margin: system.comms_link_margin.low\n"
    )

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "integrated_return_vehicle",
            "scenario_configuration": "replaceable_tps",
            "selected_host_platform_key": "Rocket Lab::Pioneer-class Carrier",
        },
    )

    assert "selected_host_platform_key" not in store.run_metadata
    assert store.run_metadata["onboard_vehicle_capability"]["capability_role"] == ("integrated_vehicle_bus")
    assert store.run_metadata["onboard_vehicle_capability"]["avg_power_W"] == 750.0
    assert all(
        control.get("selection_field") != "selected_host_platform_key"
        for control in store.run_metadata["scenario_parameter_controls"]
    )
    deorbit = store.require("mission.deorbit_disposal")
    assert deorbit.values["propulsion_delta_v_capacity_ms"] is not None
    assert "selected_host_platform_key" not in deorbit.values
    assert "host_platform_delta_v_capacity_ms" not in deorbit.values
    assert "selected_host_platform_key" not in store.require("system.comms_link_margin").values


def test_declared_external_platform_retains_host_provenance(tmp_path: Path) -> None:
    stack_path = tmp_path / "host-minimal.yaml"
    stack_path.write_text(
        "schema_version: '1.0'\n"
        "name: host-minimal\n"
        "modules:\n"
        "  mission:\n"
        "    deorbit_disposal: mission.deorbit_disposal.low\n"
    )

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "selected_host_platform_key": "AAC Clyde Space::EPIC 6U + PM200",
        },
    )

    deorbit = store.require("mission.deorbit_disposal")
    assert deorbit.values["selected_host_platform_key"] == "AAC Clyde Space::EPIC 6U + PM200"
    assert deorbit.values["host_platform_delta_v_capacity_ms"] is not None
    assert deorbit.values["propulsion_delta_v_capacity_ms"] == deorbit.values["host_platform_delta_v_capacity_ms"]


def test_pioneer_capsule_replaces_legacy_reentry_profiles(
    tmp_path: Path,
) -> None:
    stack_path = tmp_path / "stack.yaml"
    stack_path.write_text(
        "schema_version: '1.0'\n"
        "name: mission-dynamics-subset\n"
        "modules:\n"
        "  mission:\n"
        "    entry_trajectory: mission.entry_trajectory.low\n"
        "    deorbit_disposal: mission.deorbit_disposal.low\n"
        "    entry_corridor: mission.entry_corridor.low\n"
        "  safety:\n"
        "    reentry_dispersion: safety.reentry_dispersion.low\n"
    )

    runner = PlatformRunner()
    hosted = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "selected_host_platform_key": "EnduroSat::8U Platform + IFM Nano",
        },
    )
    free_flyer = runner.run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "bus_capsule_return",
            "scenario_configuration": "pioneer",
        },
    )

    hosted_deorbit = hosted.require("mission.deorbit_disposal").values
    hosted_corridor = hosted.require("mission.entry_corridor").values
    hosted_dispersion_record = hosted.require("safety.reentry_dispersion")
    hosted_dispersion = hosted_dispersion_record.values

    assert hosted_deorbit.get("reentry_control_regime") == "host_constrained_natural_decay"
    assert float(hosted_corridor.get("nominal_fpa_deg")) == float(hosted_deorbit.get("recommended_entry_fpa_deg"))
    assert hosted_dispersion.get("trajectory_propagation_model") == "ballistic_zero_lift_3dof"
    assert hosted_dispersion.get("crosstrack_source") == "assumed_gaussian_regime_table"
    assert hosted_dispersion.get("density_perturbation_model") == "two_layer_correlated_scale"
    assert float(hosted_dispersion.get("density_scale_corr_coef")) == pytest.approx(0.65)
    assert float(hosted_dispersion.get("density_transition_alt_km")) == pytest.approx(60.0)
    assert "skip-out/duration-limit/non-impact" in str(hosted_dispersion.get("tail_handling_policy"))
    assert "conditional on retained impact samples" in str(hosted_dispersion.get("tail_handling_policy"))
    assert isinstance(hosted_dispersion.get("north_offsets_m"), list)
    assert isinstance(hosted_dispersion.get("east_offsets_m"), list)
    assert isinstance(hosted_dispersion.get("alongtrack_offsets_m"), list)
    assert isinstance(hosted_dispersion.get("crosstrack_offsets_m"), list)
    assert len(hosted_dispersion.get("north_offsets_m") or []) == int(hosted_dispersion.get("sample_count", 0))
    assert len(hosted_dispersion.get("east_offsets_m") or []) == int(hosted_dispersion.get("sample_count", 0))
    assert float(hosted_dispersion.get("sigma_north_m")) == pytest.approx(float(hosted_dispersion.get("sigma_lat_m")))
    assert float(hosted_dispersion.get("sigma_east_m")) == pytest.approx(float(hosted_dispersion.get("sigma_lon_m")))
    assert int(hosted_dispersion.get("retained_sample_count")) == int(hosted_dispersion.get("sample_count"))
    assert int(hosted_dispersion.get("attempted_sample_count")) == (
        int(hosted_dispersion.get("retained_sample_count")) + int(hosted_dispersion.get("excluded_sample_count"))
    )
    assert int(hosted_dispersion.get("skip_out_excluded_count")) == (
        int(hosted_dispersion.get("skip_out_finite_downrange_excluded_count"))
        + int(hosted_dispersion.get("skip_out_nonfinite_downrange_excluded_count"))
    )
    assert int(hosted_dispersion.get("skip_out_excluded_count")) == 0
    assert int(hosted_dispersion.get("duration_limit_exceeded_count")) > 0
    for legacy_result_id in (
        "mission.deorbit_disposal",
        "mission.entry_corridor",
        "mission.entry_trajectory",
        "safety.reentry_dispersion",
    ):
        assert free_flyer.get(legacy_result_id) is None

    capsule_entry = free_flyer.require("mission.entry_descent.capsule")
    capsule_dispersion = free_flyer.require("mission.coupled_dispersion.capsule")
    assert capsule_entry.values["body_id"] == "capsule"
    assert capsule_dispersion.values["attempted_sample_count"] == 64
    assert capsule_dispersion.values["parent_population_count"] > 0


def test_entry_tps_l2_block_uses_material_kinetics_contract() -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "entry_tps_fidelity": "dec_braun_decomposing",
            "selected_tps_material": "P50",
        },
    )

    entry_tps = store.require("mission.entry_tps")
    assert entry_tps.status is AnalysisStatus.blocked
    required_inputs = entry_tps.values.get("required_inputs")
    missing_inputs = entry_tps.values.get("missing_inputs")
    material_readiness = entry_tps.values.get("material_readiness")

    assert isinstance(required_inputs, list)
    assert isinstance(missing_inputs, list)
    assert len(required_inputs) > 0
    assert len(missing_inputs) > 0
    assert set(missing_inputs).issubset(set(required_inputs))
    assert "material_kinetics.arrhenius.fiber.pre_exponential_1_s" in required_inputs
    assert isinstance(material_readiness, dict)
    assert "HARLEM" in material_readiness
    assert material_readiness["HARLEM"]["status"] in {"ready", "blocked"}
    assert entry_tps.provenance.get("l2_kinetics_catalogue") == "data/catalogue/tps/l2_material_kinetics.yaml"


def test_entry_tps_l2_executes_when_selected_material_has_complete_kinetics() -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "entry_tps_fidelity": "dec_braun_decomposing",
            "selected_tps_material": "HARLEM",
        },
    )

    entry_tps = store.require("mission.entry_tps")
    assert entry_tps.status in {AnalysisStatus.valid, AnalysisStatus.warning}
    assert entry_tps.values.get("fidelity_rung") == "L2"
    assert entry_tps.values.get("selected_material_evaluated") == "HARLEM"
    assert isinstance(entry_tps.values.get("in_depth_char_fraction_profiles"), list)
    assert entry_tps.values.get("char_depth_m") is not None
    assert isinstance(entry_tps.values.get("missing_inputs"), list)
    assert not entry_tps.values.get("missing_inputs")
    assert entry_tps.values.get("recession_coupled_sizing") is True
    total_thickness_m = float(entry_tps.values["recommended_thickness_m"])
    effective_thickness_m = float(entry_tps.values["effective_thermal_thickness_m"])
    recession_depth_m = float(entry_tps.values["recession_depth_m"])
    assert abs(total_thickness_m - (effective_thickness_m + recession_depth_m)) < 1.0e-12
    assert entry_tps.values.get("payload_temperature_limit_k") == 310.0
    assert entry_tps.values.get("bondline_temperature_limit_k") == 523.15


def test_entry_tps_l3_external_method_is_explicitly_blocked_without_adapter() -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "entry_tps_fidelity": "cma_charring",
            "selected_tps_material": "HARLEM",
        },
    )

    entry_tps = store.require("mission.entry_tps")
    assert entry_tps.status is AnalysisStatus.blocked
    assert entry_tps.values.get("fidelity_method") == "cma_charring"
    assert entry_tps.values.get("fidelity_rung") == "L3"
    assert entry_tps.values.get("external_adapter_status") == "not_configured"
    required_outputs = entry_tps.values.get("external_required_outputs")
    assert isinstance(required_outputs, list)
    assert "char_depth_m" in required_outputs


def test_platform_export_is_assembled_from_result_store_only() -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )

    export = assemble_platform_export(store)

    assert export["schema_version"] == "1.0"
    assert export["results"]["mission.orbital_lifetime"]["module_id"] == ("mission.orbital_lifetime.low")
    assert export["migration_note"].startswith("First platform export")


def test_platform_canonical_export_adapter_is_v4_compatible() -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )

    export = assemble_platform_canonical_export(store)

    assert export["schema_version"] == "4.0"
    assert isinstance(export["gate_readiness"], list)
    assert isinstance(export["trusted_picture"], dict)
    assert isinstance(export["external_dependencies"], list)
    assert isinstance(export["architecture_budgets"], dict)
    concept = str(store.run_metadata["selected_concept"])
    assert concept in export["architecture_budgets"]
