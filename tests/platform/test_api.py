from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from process.platform.api import create_app
from process.platform.api._selection import _resolve_orbit_access_context
from process.platform.api._system import _build_system_pbs_rows
from process.platform.api.compatibility import build_architecture_compatibility_response
from process.platform.api.models import (
    MissionClosureEvidenceResponse,
    MissionOrbitAccessSummary,
    SystemPhysicalEvidenceResponse,
)
from process.platform.api.plots import build_groundtrack_plot
from process.platform.result_store import ResultStore
from process.platform.runner import PlatformRunner
from schema.analysis_contracts import AnalysisResultRecord, AnalysisStatus


def test_local_vite_fallback_port_is_permitted_by_cors(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    ResultStore().write_json(store_path)

    response = TestClient(create_app(result_store_path=store_path)).get(
        "/openapi.json",
        headers={"Origin": "http://127.0.0.1:5176"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5176"


def test_non_localised_terminal_groundtrack_has_no_recovery_marker(tmp_path: Path) -> None:
    payload = build_groundtrack_plot(
        tmp_path,
        "Hosted_IOD",
        groundtrack_override={
            "non_localised_band_latitude_deg": 51.6,
            "terminal_disposition_kind": "passive_decay",
        },
    )

    names = {trace.get("name") for trace in payload.figure["data"]}
    assert "Non-localised re-entry latitude band" in names
    assert "Recovery Zone" not in names
    assert any("unconstrained longitude" in note for note in payload.notes)


def test_groundtrack_uses_selected_hosted_definition_when_terminal_records_are_absent(
    tmp_path: Path,
) -> None:
    store = ResultStore(
        run_metadata={
            "selected_architecture": "hosted_cubelab_iod",
            "selected_concept": "Hosted_IOD",
            "selected_scenario": {
                "slug": "hosted_reentry",
                "configuration": "data_only",
            },
        }
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)

    response = TestClient(
        create_app(result_store_path=store_path, mission_path=Path("MISSION.yaml"))
    ).get("/api/v2/plots/mission/groundtrack")

    assert response.status_code == 200, response.json()
    trace_names = {trace.get("name") for trace in response.json()["figure"]["data"]}
    assert "Non-localised re-entry latitude band" in trace_names
    assert "Recovery Zone" not in trace_names


def test_groundtrack_unknown_store_fails_closed_without_recovery_marker(tmp_path: Path) -> None:
    store = ResultStore(
        run_metadata={
            "selected_architecture": "hosted_cubelab_iod",
            "selected_concept": "Hosted_IOD",
        }
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)

    response = TestClient(
        create_app(result_store_path=store_path, mission_path=Path("MISSION.yaml"))
    ).get("/api/v2/plots/mission/groundtrack")

    assert response.status_code == 200, response.json()
    trace_names = {trace.get("name") for trace in response.json()["figure"]["data"]}
    assert "Non-localised re-entry latitude band" in trace_names
    assert "Recovery Zone" not in trace_names


def test_groundtrack_selected_controlled_definition_retains_recovery_marker(
    tmp_path: Path,
) -> None:
    store = ResultStore(
        run_metadata={
            "selected_architecture": "free_flyer_inhouse",
            "selected_concept": "Free_Flyer_Inhouse",
            "selected_scenario": {
                "slug": "integrated_return_vehicle",
                "configuration": "replaceable_tps",
            },
        }
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)

    response = TestClient(
        create_app(result_store_path=store_path, mission_path=Path("MISSION.yaml"))
    ).get("/api/v2/plots/mission/groundtrack")

    assert response.status_code == 200, response.json()
    trace_names = {trace.get("name") for trace in response.json()["figure"]["data"]}
    assert "Recovery Zone" in trace_names


def test_terminal_disposition_endpoint_keeps_bus_and_capsule_separate(tmp_path: Path) -> None:
    store = ResultStore(
        run_metadata={
            "selected_scenario": {"slug": "bus_capsule_return", "configuration": "mira"}
        }
    )
    store.add(
        AnalysisResultRecord(
            id="mission.terminal_disposition.bus.p_bus_disposal",
            module_id="scenario.terminal_disposition.execution",
            status=AnalysisStatus.warning,
            values={
                "body_id": "bus",
                "terminal_node_id": "p_bus_disposal",
                "disposition_kind": "passive_decay",
                "evidence_version": "1.0",
            },
            warnings=["non-localised screening evidence"],
        )
    )
    store.add(
        AnalysisResultRecord(
            id="mission.terminal_disposition.capsule.p_capsule_recovery",
            module_id="scenario.terminal_disposition.execution",
            status=AnalysisStatus.valid,
            values={
                "body_id": "capsule",
                "terminal_node_id": "p_capsule_recovery",
                "disposition_kind": "controlled_recovery",
                "evidence_version": "1.0",
                "recovery_zone_ref": "mission.recovery_zone",
            },
        )
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)

    response = TestClient(create_app(result_store_path=store_path)).get(
        "/api/v2/mission/terminal-dispositions"
    )

    assert response.status_code == 200, response.json()
    assert response.json() == {
        "schema_version": "1.0",
        "selected_scenario": {"slug": "bus_capsule_return", "configuration": "mira"},
        "bodies": [
            {
                "body_id": "bus",
                "terminal_node_id": "p_bus_disposal",
                "disposition_kind": "passive_decay",
                "evidence_version": "1.0",
                "status": "warning",
                "recovery_zone_ref": None,
                "warnings": ["non-localised screening evidence"],
                "decay_envelope": {
                    "evidence_status": "warning",
                    "duration_lower_yr": None,
                    "duration_upper_yr": None,
                    "altitude_profile_km": {},
                    "latitude_band_limit_deg": None,
                    "longitude_unconstrained": True,
                    "crosses_land_and_ocean": True,
                    "casualty_localised": False,
                    "model_scope": "per_body_decay_inputs_pending",
                    "source_result_ids": [],
                    "warnings": [
                        "Scenario-scoped orbital-lifetime evidence is not attributed to this terminal body; declare body-specific mass, drag area, and post-burn perigee before publishing a duration.",
                        "Expected casualty remains non-localised screening evidence until WS-S; this envelope is not a location-weighted casualty result.",
                    ],
                },
            },
            {
                "body_id": "capsule",
                "terminal_node_id": "p_capsule_recovery",
                "disposition_kind": "controlled_recovery",
                "evidence_version": "1.0",
                "status": "valid",
                "recovery_zone_ref": "mission.recovery_zone",
                "warnings": [],
                "decay_envelope": None,
            },
        ],
    }


def test_terminal_disposition_endpoint_projects_single_body_passive_decay_evidence(
    tmp_path: Path,
) -> None:
    store = ResultStore(
        run_metadata={
            "selected_scenario": {"slug": "hosted_reentry", "configuration": "data_only"}
        }
    )
    store.add(
        AnalysisResultRecord(
            id="mission.terminal_disposition.primary.p_disposal",
            module_id="scenario.terminal_disposition.execution",
            status=AnalysisStatus.warning,
            values={
                "body_id": "primary",
                "terminal_node_id": "p_disposal",
                "disposition_kind": "passive_decay",
                "evidence_version": "1.0",
            },
        )
    )
    store.add(
        AnalysisResultRecord(
            id="mission.orbital_lifetime",
            module_id="mission.orbital_lifetime.low",
            status=AnalysisStatus.valid,
            values={
                "lifetime_solar_max_yr": 1.76,
                "lifetime_solar_min_yr": 20.92,
                "h_p_km": 280.0,
                "h_a_km": 550.0,
            },
        )
    )
    store.add(
        AnalysisResultRecord(
            id="mission.deorbit_disposal",
            module_id="mission.deorbit_disposal.low",
            status=AnalysisStatus.warning,
            values={"selected_launch_nominal_inclination_deg": 97.6},
        )
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)

    response = TestClient(create_app(result_store_path=store_path)).get(
        "/api/v2/mission/terminal-dispositions"
    )

    assert response.status_code == 200
    envelope = response.json()["bodies"][0]["decay_envelope"]
    assert envelope["duration_lower_yr"] == pytest.approx(1.76)
    assert envelope["duration_upper_yr"] == pytest.approx(20.92)
    assert envelope["altitude_profile_km"] == {
        "post_burn_perigee_km": 280.0,
        "initial_apogee_km": 550.0,
        "entry_interface_km": 120.0,
    }
    assert envelope["latitude_band_limit_deg"] == pytest.approx(97.6)
    assert envelope["longitude_unconstrained"] is True
    assert envelope["casualty_localised"] is False
    assert envelope["model_scope"] == "single_body_passive_decay_screening"


def test_terminal_disposition_endpoint_projects_real_hosted_decay_evidence(
    tmp_path: Path,
) -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)

    response = TestClient(create_app(result_store_path=store_path)).get(
        "/api/v2/mission/terminal-dispositions"
    )

    assert response.status_code == 200
    envelope = response.json()["bodies"][0]["decay_envelope"]
    assert envelope["model_scope"] == "single_body_passive_decay_screening"
    assert envelope["duration_lower_yr"] is not None
    assert envelope["duration_upper_yr"] is not None
    assert envelope["duration_lower_yr"] <= envelope["duration_upper_yr"]
    assert envelope["altitude_profile_km"]["post_burn_perigee_km"] > 0.0
    assert envelope["latitude_band_limit_deg"] is not None
    assert envelope["longitude_unconstrained"] is True
    assert envelope["casualty_localised"] is False


def test_irv_pbs_is_hierarchical_and_closes_to_160_plus_40_kg() -> None:
    def record(result_id: str, values: dict[str, object]) -> AnalysisResultRecord:
        return AnalysisResultRecord(
            id=result_id,
            module_id=f"{result_id}.low",
            status=AnalysisStatus.valid,
            values=values,
        )

    rows = _build_system_pbs_rows(
        mission_entry={"payload_mass_kg": 40.0},
        mass_budget=record(
            "system.mass_budget",
            {
                "selected_propulsion_system_key": "dawn_sd70",
                "selected_propulsion_system_wet_mass_kg": 50.0,
            },
        ),
        power_budget=record(
            "system.power_budget",
            {
                "power_modes": [
                    {
                        "mode_id": "deorbit_propulsion",
                        "payload_w": 10.0,
                        "heater_w": 20.0,
                        "bus_w": 15.0,
                        "comms_w": 12.0,
                        "adcs_w": 8.0,
                    }
                ]
            },
        ),
        deorbit_disposal=record(
            "mission.deorbit_disposal",
            {"propulsion_burn_power_W": 100.0},
        ),
    )

    by_code = {row.pbs_code: row for row in rows}
    assert len(rows) >= 40
    assert by_code["1.0"].mass_kg == pytest.approx(200.0)
    assert by_code["1.1"].mass_kg == pytest.approx(200.0)
    assert by_code["4.0"].mass_kg == pytest.approx(50.0)
    assert by_code["10.0"].mass_kg == pytest.approx(43.0)
    assert by_code["10.2"].mass_kg == pytest.approx(40.0)
    assert by_code["4.1"].power_w == pytest.approx(100.0)
    assert by_code["4.1"].parent_item_id == by_code["4.0"].item_id


def test_orbit_access_uses_onboard_capability_without_creating_a_host() -> None:
    context = _resolve_orbit_access_context(
        mission={
            "shared": {"orbit_alt_km": 550.0, "average_power_W": 10.0},
            "launch": {},
            "spacecraft_bus_options": [
                {"vendor": "Rocket Lab", "model": "Pioneer-class Carrier"}
            ],
        },
        mission_entry={"entry_mass_kg": 120.0, "payload_mass_kg": 15.0},
        run_metadata={
            "selected_scenario_features": ["uses_onboard_power"],
            "scenario_parameter_controls": [
                {"selection_field": "scenario_configuration"}
            ],
            "selected_host_platform_key": "Rocket Lab::Pioneer-class Carrier",
            "onboard_vehicle_capability": {
                "capability_role": "integrated_vehicle_bus",
                "avg_power_W": 180.0,
                "max_prop_kg": 25.0,
                "available_payload_volume_U": 15.0,
                "max_payload_mass_kg": 15.0,
            },
        },
    )

    assert context["selected_host_platform_key"] is None
    assert context["host_platform_options"] == []
    assert context["selected_platform"]["capability_role"] == "integrated_vehicle_bus"
    assert context["selected_platform"]["avg_power_W"] == 180.0
    assert any("self-contained vehicle" in note for note in context["notes"])


def test_integrated_compatibility_uses_internal_budgets_and_launch_interface() -> None:
    payload = build_architecture_compatibility_response(
        uq_mode="distribution",
        run_metadata={
            "selected_concept": "Integrated Return Vehicle",
            "scenario_parameter_controls": [
                {"selection_field": "scenario_configuration"}
            ],
            "selected_host_platform_key": "Rocket Lab::Pioneer-class Carrier",
        },
        stack_metadata={"name": "default"},
        mission_entry={},
        orbit_access=MissionOrbitAccessSummary(
            launch_vehicle="Falcon 9",
            selected_platform_available_payload_volume_u=15.0,
            selected_platform_max_payload_mass_kg=15.0,
            selected_platform_max_prop_kg=25.0,
            selected_platform_avg_power_w=180.0,
        ),
        mission_evidence=MissionClosureEvidenceResponse(
            principal_question="Can the mission close?",
            verdict="OPEN",
            confidence="screening",
            critical_blocker="qualification",
        ),
        system_evidence=SystemPhysicalEvidenceResponse(),
    )

    basis = {row.key: row for row in payload.accommodation_basis}
    assert payload.selected_host_platform_key is None
    assert "Internal payload-to-vehicle volume allocation 15.00 U" in basis["volume"].platform_basis
    assert "Onboard vehicle power budget 180.00 W" in basis["power"].platform_basis
    assert "Launch-vehicle mechanical" in basis["mechanical"].platform_basis


def _write_store(path: Path) -> None:
    store = ResultStore(
        run_metadata={
            "selected_architecture": "free_flyer_bus",
            "selected_scenario_features": [
                "uses_free_surface_thermal",
                "uses_onboard_power",
            ],
        },
        stack_metadata={"name": "default"},
    )
    store.warnings.extend(["example warning"])
    store.add(
        AnalysisResultRecord(
            id="mission.visibility_contact_windows",
            module_id="mission.visibility_contact_windows.low",
            status=AnalysisStatus.valid,
        )
    )
    store.add(
        AnalysisResultRecord(
            id="system.comms_link_margin",
            module_id="system.comms_link_margin.low",
            status=AnalysisStatus.warning,
            warnings=["margin under threshold"],
        )
    )
    store.add(
        AnalysisResultRecord(
            id="regulatory.debris_lifetime",
            module_id="regulatory.debris_lifetime.low",
            status=AnalysisStatus.blocked,
            dependencies=["mission.visibility_contact_windows"],
        )
    )
    store.write_json(path)


def _write_plot_datasets(outputs_dir: Path) -> None:
    groundtrack = {
        "Hosted_IOD": {
            "eip_lat_deg": 30.0,
            "eip_lon_deg": -165.0,
            "burn_lat_deg": 31.0,
            "burn_lon_deg": -164.0,
            "recovery_lat_deg": 29.0,
            "recovery_lon_deg": -166.0,
            "arc": [
                {"lat_deg": 31.0, "lon_deg": -164.0, "phase": "deorbit"},
                {"lat_deg": 30.0, "lon_deg": -165.0, "phase": "entry"},
                {"lat_deg": 29.0, "lon_deg": -166.0, "phase": "descent"},
            ],
        }
    }
    (outputs_dir / "groundtrack.json").write_text(json.dumps(groundtrack))

    entry_corridor = {
        "Hosted_IOD": {
            "q_peak_W_m2": 1.6e6,
            "Q_total_J_m2": 3.2e8,
            "sizing_trajectories": {
                "nominal": {
                    "time_s": [0.0, 10.0, 20.0],
                    "altitude_km": [120.0, 100.0, 80.0],
                    "heating_rate_W_m2": [1.0e6, 1.5e6, 1.2e6],
                    "velocity_ms": [7800.0, 7700.0, 7600.0],
                },
                "hf_sizing": {
                    "time_s": [0.0, 10.0, 20.0],
                    "altitude_km": [120.0, 98.0, 79.0],
                    "heating_rate_W_m2": [1.2e6, 1.7e6, 1.3e6],
                    "velocity_ms": [7800.0, 7690.0, 7590.0],
                },
                "hl_sizing": {
                    "time_s": [0.0, 10.0, 20.0],
                    "altitude_km": [120.0, 102.0, 81.0],
                    "heating_rate_W_m2": [0.9e6, 1.4e6, 1.1e6],
                    "velocity_ms": [7800.0, 7710.0, 7610.0],
                },
            }
        }
    }
    (outputs_dir / "entry_corridor.json").write_text(json.dumps(entry_corridor))

    mc = pd.DataFrame(
        {
            "touchdown_lat_offset_m": [1000.0, -500.0, 200.0, -1200.0],
            "touchdown_lon_offset_m": [800.0, -200.0, 300.0, -900.0],
            "peak_heating_rate_W_m2": [1.1e6, 1.4e6, 1.2e6, 1.5e6],
            "feasible": [True, True, True, True],
        }
    )
    mc.to_parquet(outputs_dir / "monte_carlo.parquet")


def _write_stack_with_selection_defaults(
    path: Path,
    *,
    uq_mode: str = "distribution",
    entry_tps_fidelity: str = "engineering_correlation",
    selected_tps_material: str = "P50",
) -> None:
    path.write_text(
        "\n".join(
            [
                'schema_version: "1.0"',
                'name: "test stack"',
                "selection_defaults:",
                f"  uq_mode: {uq_mode}",
                f"  entry_tps_fidelity: {entry_tps_fidelity}",
                f"  selected_tps_material: {selected_tps_material}",
                "modules: {}",
            ]
        )
    )


def _write_mission_and_trade_inputs(tmp_path: Path) -> tuple[Path, Path]:
    mission_path = tmp_path / "MISSION.yaml"
    mission_payload = {
        "programme": {
            "funding_envelope_GBP": 3_000_000,
            "team_size": 8,
            "schedule_months": 18.0,
            "blended_rate_GBP": 75_000,
            "launch_cost_GBP": 250_000,
        },
        "cost_model": {
            "milestone_costs": {
                "A0-M1": {
                    "headcount": 2,
                    "nre": True,
                    "direct_costs": [],
                },
                "F0-M2": {
                    "headcount": 1,
                    "nre": True,
                    "direct_costs": [
                        {
                            "type": "regulatory",
                            "amount_GBP": 15_000,
                            "description": "CAA pre-application package",
                            "confidence": "ASSUMED",
                        }
                    ],
                },
            },
            "programme_direct_costs": [
                {
                    "type": "procurement",
                    "amount_GBP": 250_000,
                    "description": "Launch rideshare",
                    "confidence": "PRELIMINARY",
                },
                {
                    "type": "test_facility",
                    "amount_GBP": 45_000,
                    "description": "TVAC campaign",
                    "confidence": "ASSUMED",
                },
            ]
        },
        "cubesat_platforms": [
            {
                "vendor": "EnduroSat",
                "model": "8U Platform + IFM Nano",
                "integration_cost_gbp": {
                    "icd_engineering": 25_000,
                    "acceptance_testing": 30_000,
                    "integration_management": 15_000,
                },
            }
        ],
    }
    mission_path.write_text(json.dumps(mission_payload))

    trade_path = tmp_path / "trade_study.json"
    trade_payload = {
        "cost": {
            "topdown": {
                "p50_GBP": 1_736_500,
            },
            "programme_configs": [
                {"maut_score": 0.9, "total_config_cost_GBP": 480_000},
                {"maut_score": 0.3, "total_config_cost_GBP": 560_000},
            ],
        }
    }
    trade_path.write_text(json.dumps(trade_payload))
    return mission_path, trade_path


def _write_hosted_store(path: Path) -> None:
    store = ResultStore(
        run_metadata={
            "selected_architecture": "hosted_cubelab_iod",
            "selected_concept": "Hosted_IOD",
            "selected_scenario_features": ["uses_host_regulated_thermal"],
            "scenario_parameter_controls": [
                {"selection_field": "selected_host_platform_key"}
            ],
        },
        stack_metadata={"name": "default"},
    )
    store.add(
        AnalysisResultRecord(
            id="system.mass_budget",
            module_id="system.mass_budget.low",
            status=AnalysisStatus.warning,
            values={
                "tps_mass_kg": 0.6,
                "recovery_mass_kg": 1.2,
                "mass_margin_kg": -1.0,
            },
        )
    )
    store.add(
        AnalysisResultRecord(
            id="system.power_budget",
            module_id="system.power_budget.low",
            status=AnalysisStatus.warning,
            values={
                "average_power_W": 15.0,
                "peak_W": 18.0,
                "eclipse_W": 12.0,
                "power_margin_fraction": -0.1,
                "power_modes": [
                    {
                        "mode_id": "nominal_science",
                        "duty_cycle_frac": 0.35,
                        "regime": "daylight",
                        "thermal_case_id": "C1",
                        "thermal_case_source": "standard_case_catalogue.C1",
                        "heater_duty_fraction": 0.8,
                        "payload_w": 5.0,
                        "heater_w": 1.84,
                        "bus_w": 2.0,
                        "comms_w": 1.5,
                        "adcs_w": 1.2,
                        "total_w": 11.54,
                        "margin_w": -0.54,
                        "status": "infeasible",
                        "concern": "mode total exceeds kit power budget",
                    }
                ],
                "kit_form_factor": "8U",
                "kit_power_budget_W": 11.0,
                "kit_power_budget_source": "{placeholder}",
                "kit_power_budget_placeholder": True,
                "kit_peak_margin_W": 0.0,
                "kit_peak_status": "OPEN",
                "survival_energy_required_Wh": 160.0,
                "survival_energy_available_Wh": 120.0,
                "survival_energy_margin_Wh": -40.0,
                "survival_energy_pass": False,
                "kit_survival_status": "OPEN",
                "closes_at_kit_class": None,
                "battery_capacity_source": "{placeholder}",
            },
            warnings=["power margin below zero"],
        )
    )
    store.add(
        AnalysisResultRecord(
            id="system.pointing_budget",
            module_id="system.pointing_budget.low",
            status=AnalysisStatus.valid,
            values={"margin_deg": 0.2},
        )
    )
    store.add(
        AnalysisResultRecord(
            id="system.comms_link_margin",
            module_id="system.comms_link_margin.low",
            status=AnalysisStatus.valid,
            values={"margin_dB": 14.0, "data_rate_kbps": 0.5},
        )
    )
    store.add(
        AnalysisResultRecord(
            id="system.science_return",
            module_id="system.science_return.low",
            status=AnalysisStatus.warning,
            values={
                "science_verdict": "OPEN",
                "critical_blocker": (
                    "Host cadence unsourced: contact_windows_per_day is null for selected architecture; "
                    "science return stays OPEN."
                ),
                "mvp_returns": None,
                "storage_peak_pct": None,
                "storage_series": [],
                "gen_per_orbit_mb": 0.25,
                "downlink_per_orbit_mb": None,
                "net_per_orbit_mb": None,
                "tiers": {"l0": None, "l1": None, "l2": None, "l3": None},
                "tier_return_state": {
                    "l0": "na",
                    "l1": "na",
                    "l2": "na",
                    "l3": "na",
                },
                "generation_sources": [
                    {
                        "name": "Health telemetry",
                        "rate_mb": 0.04,
                        "tier": "L0",
                        "source": "data/catalogue/biology/science_return_assumptions.yaml",
                    },
                    {
                        "name": "Experiment telemetry",
                        "rate_mb": 0.08,
                        "tier": "L1",
                        "source": "mission.vehicle.payload.science_data_rate_kbps",
                    },
                    {
                        "name": "Sample imaging",
                        "rate_mb": 0.08,
                        "tier": "L2",
                        "source": "mission.vehicle.payload.science_data_rate_kbps",
                    },
                    {
                        "name": "Raw archive",
                        "rate_mb": 0.05,
                        "tier": "L3",
                        "source": "mission.vehicle.payload.science_data_rate_kbps",
                    },
                ],
                "downlink_rate_kbps": 9.6,
                "link_margin_dB": 14.0,
                "contact_windows_per_day": None,
                "contact_duration_min": 12.0,
                "storage_capacity_gb": 2.0,
                "total_generation_kbps": 0.55,
                "tier_split_source": "data/catalogue/biology/science_return_assumptions.yaml",
                "sources": [
                    "mission.vehicle.payload.science_data_rate_kbps",
                    "selected_platform.onorbit_comms.allocated_downlink_kbps",
                    "data/operations/profiles.yaml#architectures[hosted_cubelab_iod]",
                    "mission.reentry_kit.survival_unit.storage_gb",
                ],
                "open_actions": [
                    "Host cadence unsourced: contact_windows_per_day is null for selected architecture; science return stays OPEN.",
                ],
            },
        )
    )
    store.add(
        AnalysisResultRecord(
            id="system.comms_payload_ops",
            module_id="system.comms_payload_ops.low",
            status=AnalysisStatus.warning,
            values={
                "margin_nominal_dB": 14.0,
                "margin_p50_dB": 13.3,
                "reliability_p_margin_ge_0": 0.91,
                "contact_minutes_per_day": 41.5,
                "downlink_capacity_mbit_day": 1.24,
                "generated_science_mbit_day": 43.2,
                "capacity_fraction": 0.0287,
                "closed": False,
            },
            warnings=["downlink capacity is below generated science volume"],
        )
    )
    store.add(
        AnalysisResultRecord(
            id="system.payload_thermal_control",
            module_id="system.payload_thermal_control.low",
            status=AnalysisStatus.warning,
            values={
                "thermal_margin_K": -0.6,
                "thermal_margin_hot_K": -0.8,
                "thermal_margin_cold_K": 0.2,
                "science_margin_hot_K": -0.8,
                "science_margin_cold_K": 0.2,
                "sample_gradient_K": 0.7,
                "science_worst_case_hot_id": "H1",
                "science_worst_case_cold_id": "C1",
                "worst_case_id": "hot_case",
                "biology_hot_limit_K": 312.15,
                "biology_cold_limit_K": 308.15,
                "biology_compliance_pass": False,
                "band_low_K": 307.9,
                "band_high_K": 313.1,
                "band_status": "warning",
                "stiffness_ratio": 1.08,
                "force_radau_used": False,
                "total_wall_clock_s": 0.74,
                "provider_kinds": ["host_regulated"],
                "host_authority_state": "sourced",
                "host_interface_min_K": 283.15,
                "host_interface_max_K": 303.15,
                "host_interface_source": "mission.payload.biological_requirements.host_interface_*_K",
                "heater_installed_w": 2.3,
                "heater_required_w": 5.1,
                "heater_sufficient": False,
                "mount_interface": {
                    "from_node": 29,
                    "to_node": 30,
                    "g_low_W_per_K": 0.3,
                    "g_nominal_W_per_K": 1.5,
                    "g_high_W_per_K": 5.0,
                    "rationale": "mount foot to host boundary (PRIMARY sensitivity driver)",
                },
                "conductance_sensitivity": {
                    "rows": [
                        {
                            "variant": "low",
                            "hot_margin_K": -1.6,
                            "cold_margin_K": 0.7,
                            "binds": "hot",
                            "note": "Lower conductance isolates payload from host swings.",
                        },
                        {
                            "variant": "nominal",
                            "hot_margin_K": -0.8,
                            "cold_margin_K": 0.2,
                            "binds": "hot",
                            "note": "Nominal mounting conductance baseline.",
                        },
                        {
                            "variant": "high",
                            "hot_margin_K": -0.2,
                            "cold_margin_K": -0.5,
                            "binds": "cold",
                            "note": "Higher conductance improves hot rejection but hurts cold.",
                        },
                    ]
                },
            },
            warnings=["payload thermal margin is negative against declared temperature limits"],
        )
    )
    store.add(
        AnalysisResultRecord(
            id="mission.deorbit_disposal",
            module_id="mission.deorbit_disposal.low",
            status=AnalysisStatus.valid,
            values={
                "propellant_mass_kg": 0.4,
                "delta_v_total_ms": 152.5,
                "delta_v_per_maneuver_ms": 152.5,
                "thrust_per_maneuver_mN": 15.0,
                "power_per_maneuver_W": 20.0,
                "total_impulse_per_maneuver_Ns": 120.0,
                "total_impulse_Ns": 120.0,
                "maneuver_count": 1,
                "burn_duration_per_maneuver_s": 840.0,
                "host_platform_delta_v_capacity_ms": 164.0,
                "host_platform_total_impulse_capacity_Ns": 130.0,
                "host_platform_max_prop_kg": 0.45,
                "selected_host_platform_key": "EnduroSat::8U Platform + IFM Nano",
                "selected_launch_vehicle": "Falcon 9 Transporter",
                "selected_launch_provider": "SpaceX",
                "selected_launch_nominal_altitude_km": 550.0,
                "selected_launch_nominal_inclination_deg": 97.6,
                "selected_orbit_altitude_km": 550.0,
                "deorbit_execution_model": "continuous_low_thrust_spiral",
                "spiral_duration_days": 64.5,
                "coast_duration_min": 47.2,
                "eip_velocity_ms": 7836.0,
            },
        )
    )
    store.add(
        AnalysisResultRecord(
            id="mission.entry_corridor",
            module_id="mission.entry_corridor.low",
            status=AnalysisStatus.valid,
            values={
                "corridor_width_deg": 2.2,
                "nominal_fpa_deg": -1.8,
                "fpa_steep_deg": -2.9,
                "fpa_shallow_deg": -0.7,
                "corridor_order_valid": True,
                "nominal_velocity_ms": 7836.0,
                "q_peak_W_m2": 1.6e6,
                "Q_total_J_m2": 3.2e8,
                "entry_downrange_km": 2010.0,
                "sizing_trajectories": {
                    "nominal": {
                        "time_s": [0.0, 10.0, 20.0],
                        "altitude_km": [120.0, 101.0, 84.0],
                        "heating_rate_W_m2": [1.0e6, 1.5e6, 1.2e6],
                        "velocity_ms": [7836.0, 7770.0, 7685.0],
                        "fpa_deg": [-1.8, -2.0, -2.2],
                    },
                    "shallow_sizing": {
                        "time_s": [0.0, 10.0, 20.0],
                        "altitude_km": [120.0, 103.0, 86.0],
                        "heating_rate_W_m2": [0.95e6, 1.45e6, 1.15e6],
                        "velocity_ms": [7836.0, 7782.0, 7702.0],
                        "fpa_deg": [-0.7, -1.1, -1.5],
                    },
                    "steep_sizing": {
                        "time_s": [0.0, 10.0, 20.0],
                        "altitude_km": [120.0, 97.0, 80.0],
                        "heating_rate_W_m2": [1.25e6, 1.75e6, 1.35e6],
                        "velocity_ms": [7836.0, 7742.0, 7650.0],
                        "fpa_deg": [-2.9, -2.5, -2.1],
                    },
                    "hf_sizing": {
                        "time_s": [0.0, 10.0, 20.0],
                        "altitude_km": [120.0, 99.0, 82.0],
                        "heating_rate_W_m2": [1.2e6, 1.7e6, 1.3e6],
                        "velocity_ms": [7836.0, 7750.0, 7660.0],
                        "fpa_deg": [-2.0, -2.2, -2.4],
                    },
                    "hl_sizing": {
                        "time_s": [0.0, 10.0, 20.0],
                        "altitude_km": [120.0, 103.0, 86.0],
                        "heating_rate_W_m2": [0.9e6, 1.4e6, 1.1e6],
                        "velocity_ms": [7836.0, 7780.0, 7700.0],
                        "fpa_deg": [-1.6, -1.8, -2.0],
                    },
                },
            },
        )
    )
    store.add(
        AnalysisResultRecord(
            id="mission.orbital_lifetime",
            module_id="mission.orbital_lifetime.low",
            status=AnalysisStatus.warning,
            values={
                "lifetime_solar_min_yr": 36.4,
                "lifetime_solar_max_yr": 140.7,
                "ballistic_coefficient_kg_m2": 32.1,
            },
            warnings=["lifetime spread remains wide under solar-min conditions"],
        )
    )
    store.add(
        AnalysisResultRecord(
            id="mission.visibility_contact_windows",
            module_id="mission.visibility_contact_windows.low",
            status=AnalysisStatus.valid,
            values={
                "sample_basis": "analysis_sample",
                "stations_with_contact": 5,
                "best_total_contact_min": 18.0,
                "station_summaries": {
                    "Shetland": {"total_contact_min": 18.0, "max_elevation_deg": 35.0, "window_count": 4},
                    "Svalbard": {"total_contact_min": 23.5, "max_elevation_deg": 41.0, "window_count": 5},
                },
            },
        )
    )
    store.add(
        AnalysisResultRecord(
            id="safety.reentry_dispersion",
            module_id="safety.reentry_dispersion.low",
            status=AnalysisStatus.valid,
            values={
                "sample_count": 40,
                "feasible_count": 38,
                "attempted_sample_count": 48,
                "retained_sample_count": 40,
                "excluded_sample_count": 8,
                "solver_failed_excluded_count": 2,
                "skip_out_excluded_count": 5,
                "skip_out_finite_downrange_excluded_count": 4,
                "skip_out_nonfinite_downrange_excluded_count": 1,
                "nonfinite_downrange_excluded_count": 1,
                "nonimpact_excluded_count": 0,
                "tail_handling_policy": (
                    "retain only surface-impact samples with finite downrange; "
                    "exclude solver failures and all skip-out/non-impact trajectories from touchdown ellipse statistics; "
                    "reported ellipse is conditional on retained impact samples"
                ),
                "lat_offsets_m": [
                    420.0, -220.0, 130.0, -515.0, 70.0, 205.0, -340.0, 610.0,
                    -110.0, 55.0, 160.0, -275.0, 300.0, -405.0, 215.0, -90.0,
                    480.0, -365.0, 140.0, -260.0, 90.0, -150.0, 260.0, -320.0,
                    380.0, -410.0, 120.0, -180.0, 280.0, -240.0, 330.0, -295.0,
                    170.0, -355.0, 245.0, -130.0, 310.0, -205.0, 150.0, -285.0,
                ],
                "lon_offsets_m": [
                    -180.0, 95.0, -70.0, 210.0, -45.0, 130.0, -190.0, 260.0,
                    -60.0, 35.0, -105.0, 165.0, -145.0, 220.0, -125.0, 55.0,
                    -240.0, 185.0, -90.0, 145.0, -40.0, 80.0, -135.0, 170.0,
                    -200.0, 230.0, -85.0, 110.0, -155.0, 125.0, -175.0, 160.0,
                    -115.0, 195.0, -150.0, 75.0, -165.0, 140.0, -95.0, 155.0,
                ],
                "peak_heating_rate_W_m2": [
                    1.05e6, 1.15e6, 1.1e6, 1.2e6, 1.08e6, 1.16e6, 1.14e6, 1.24e6,
                    1.09e6, 1.04e6, 1.13e6, 1.18e6, 1.12e6, 1.22e6, 1.11e6, 1.06e6,
                    1.2e6, 1.19e6, 1.1e6, 1.17e6, 1.07e6, 1.09e6, 1.14e6, 1.18e6,
                    1.21e6, 1.23e6, 1.1e6, 1.12e6, 1.16e6, 1.15e6, 1.19e6, 1.17e6,
                    1.13e6, 1.2e6, 1.16e6, 1.08e6, 1.18e6, 1.14e6, 1.11e6, 1.17e6,
                ],
                "north_offsets_m": [
                    420.0, -220.0, 130.0, -515.0, 70.0, 205.0, -340.0, 610.0,
                    -110.0, 55.0, 160.0, -275.0, 300.0, -405.0, 215.0, -90.0,
                    480.0, -365.0, 140.0, -260.0, 90.0, -150.0, 260.0, -320.0,
                    380.0, -410.0, 120.0, -180.0, 280.0, -240.0, 330.0, -295.0,
                    170.0, -355.0, 245.0, -130.0, 310.0, -205.0, 150.0, -285.0,
                ],
                "east_offsets_m": [
                    -180.0, 95.0, -70.0, 210.0, -45.0, 130.0, -190.0, 260.0,
                    -60.0, 35.0, -105.0, 165.0, -145.0, 220.0, -125.0, 55.0,
                    -240.0, 185.0, -90.0, 145.0, -40.0, 80.0, -135.0, 170.0,
                    -200.0, 230.0, -85.0, 110.0, -155.0, 125.0, -175.0, 160.0,
                    -115.0, 195.0, -150.0, 75.0, -165.0, 140.0, -95.0, 155.0,
                ],
                "alongtrack_offsets_m": [
                    420.0, -220.0, 130.0, -515.0, 70.0, 205.0, -340.0, 610.0,
                    -110.0, 55.0, 160.0, -275.0, 300.0, -405.0, 215.0, -90.0,
                    480.0, -365.0, 140.0, -260.0, 90.0, -150.0, 260.0, -320.0,
                    380.0, -410.0, 120.0, -180.0, 280.0, -240.0, 330.0, -295.0,
                    170.0, -355.0, 245.0, -130.0, 310.0, -205.0, 150.0, -285.0,
                ],
                "crosstrack_offsets_m": [
                    -180.0, 95.0, -70.0, 210.0, -45.0, 130.0, -190.0, 260.0,
                    -60.0, 35.0, -105.0, 165.0, -145.0, 220.0, -125.0, 55.0,
                    -240.0, 185.0, -90.0, 145.0, -40.0, 80.0, -135.0, 170.0,
                    -200.0, 230.0, -85.0, 110.0, -155.0, 125.0, -175.0, 160.0,
                    -115.0, 195.0, -150.0, 75.0, -165.0, 140.0, -95.0, 155.0,
                ],
                "sigma_north_m": 285.0,
                "sigma_east_m": 165.0,
                "sigma_alongtrack_m": 285.0,
                "sigma_crosstrack_m": 165.0,
                "sigma_lat_m": 285.0,
                "sigma_lon_m": 165.0,
                "ellipse_major_sigma_m": 300.0,
                "ellipse_minor_sigma_m": 140.0,
                "ellipse_azimuth_deg": 189.4,
                "ellipse_major_sigma_source": "computed_alongtrack",
                "ellipse_minor_sigma_source": "assumed_crosstrack",
                "ellipse_major_assumption_fraction": 0.12,
                "ellipse_minor_assumption_fraction": 0.88,
                "ground_track_azimuth_deg": 189.4,
                "assumed_crosstrack_sigma_m": 220.0,
                "trajectory_propagation_model": "ballistic_zero_lift_3dof",
                "crosstrack_source": "assumed_gaussian_regime_table",
                "density_perturbation_model": "two_layer_correlated_scale",
                "density_scale_corr_coef": 0.65,
                "density_transition_alt_km": 60.0,
            },
        )
    )
    store.add(
        AnalysisResultRecord(
            id="regulatory.debris_lifetime",
            module_id="regulatory.debris_lifetime.low",
            status=AnalysisStatus.warning,
            values={"margin_yr": -105.7, "threshold_yr": 25.0},
            warnings=["debris lifetime exceeds 25-year threshold in solar-min case"],
            dependencies=["mission.orbital_lifetime"],
        )
    )
    store.write_json(path)


def _write_hosted_mission_input(path: Path) -> None:
    payload = {
        "launch": {
            "provider": "Rocket Lab",
            "schedule": "TBD",
            "rideshare": True,
        },
        "shared": {
            "orbit_alt_km": {"value": 550},
            "average_power_W": 15.0,
        },
        "mission_phases": [
            {"id": "launch", "label": "Launch"},
            {
                "id": "orbit",
                "label": "Orbit",
                "phase_type": "operations",
                "duration_days": 30.0,
                "linked_operational_states": ["IDLE_HOLD"],
                "interface_focus": ["thermal", "power", "link", "data"],
            },
            {"id": "deorbit", "label": "De-orbit"},
            {"id": "entry", "label": "Entry"},
            {"id": "descent", "label": "Descent"},
        ],
        "cubesat_platforms": [
            {
                "vendor": "EnduroSat",
                "model": "8U Platform + IFM Nano",
                "form_factor": "8U",
                "available_payload_volume_U": 4.0,
                "max_prop_kg": 0.22,
                "isp_s": 3000.0,
                "avg_power_W": 30.0,
                "orbit_alt_km": 550.0,
            }
        ],
        "missions": [
            {
                "name": "Hosted_IOD",
                "architecture": "hosted_cubelab_iod",
                "diameter_m": 0.2,
                "payload_mass_kg": 1.4,
                "tps_material": "HARLEM",
                "subsystems": {
                    "comms_link_type": "uhf",
                },
                "comms_stack": {
                    "primary_link": "iridium_sbd",
                    "backup_link": "uhf_uart",
                },
                "reentry_kit": {
                    "entry_kit_mass_kg": 1.65,
                    "forebody": {"tps_material": "HARLEM"},
                },
                "operational_states": [
                    {
                        "name": "IDLE_HOLD",
                        "criticality": "nominal",
                        "actions": "Maintain thermal and telemetry continuity",
                    },
                    {
                        "name": "BIO_OPS",
                        "criticality": "nominal",
                        "actions": "Run payload exchange and data capture",
                    },
                    {
                        "name": "SAFE_MODE",
                        "criticality": "fault",
                        "actions": "Hold payload and preserve safe state",
                    },
                ],
            }
        ]
    }
    path.write_text(json.dumps(payload))


def _write_payload_survival_mission_input(path: Path) -> None:
    _write_hosted_mission_input(path)
    payload = json.loads(path.read_text())
    missions = payload.get("missions")
    if not isinstance(missions, list) or len(missions) == 0 or not isinstance(missions[0], dict):
        path.write_text(json.dumps(payload))
        return
    missions[0]["vehicle"] = {
        "payload": {
            "mass_kg": 1.4,
            "volume_m3": 0.005,
            "biology_min_duration_days": 90.0,
            "temperature_limits_K": [274.0, 310.0],
            "biological_requirements": {
                "temperature_setpoint_K": 310.15,
                "temperature_tolerance_K": 2.0,
                "thermal_heater_installed_W": 2.3,
            },
            "requirement_envelope": {
                "name": "nominal_37±2",
                "science_quality": {
                    "min_K": 308.15,
                    "max_K": 312.15,
                    "kind": "hard_stop",
                    "source": "requirement_envelope.science_quality (nominal_37±2)",
                },
                "survival": {
                    "min_K": 304.15,
                    "max_K": 316.15,
                    "max_duration_s": 259200.0,
                    "recoverable": True,
                    "kind": "hard_stop",
                    "source": "requirement_envelope.survival (nominal_37±2)",
                },
                "storage": {
                    "min_K": 291.15,
                    "max_K": 323.15,
                    "max_duration_s": 604800.0,
                    "recoverable": True,
                    "kind": "preference",
                    "source": "requirement_envelope.storage (nominal_37±2)",
                },
                "gradient_tolerance_K": 1.5,
                "data_validity": "L0-L2 valid",
            },
        }
    }
    path.write_text(json.dumps(payload))


def _write_mission_orbit_options_input(path: Path) -> None:
    payload = {
        "launch": {
            "provider": "SpaceX",
            "schedule": "2027-Q3",
            "rideshare": True,
        },
        "launch_candidates": ["RocketLab", "Exolaunch"],
        "shared": {
            "orbit_alt_km": {"value": 550.0},
            "average_power_W": 15.0,
        },
        "cubesat_platforms": [
            {
                "vendor": "EnduroSat",
                "model": "8U Platform + IFM Nano",
                "form_factor": "8U",
                "dry_mass_kg": 9.3,
                "isp_s": 3000.0,
                "max_prop_kg": 0.22,
                "avg_power_W": 40.0,
                "available_payload_volume_U": 4.0,
                "orbit_alt_km": 550.0,
            },
            {
                "vendor": "AAC Clyde Space",
                "model": "EPIC 6U + PM200",
                "form_factor": "6U",
                "dry_mass_kg": 8.5,
                "isp_s": 285.0,
                "max_prop_kg": 0.22,
                "avg_power_W": 15.0,
                "available_payload_volume_U": 3.0,
                "orbit_alt_km": 550.0,
            },
        ],
        "spacecraft_bus_options": [
            {
                "vendor": "Rocket Lab",
                "model": "Photon",
                "form_factor": "Smallsat bus",
                "dry_mass_kg": 170.0,
                "isp_s": 320.0,
                "max_prop_kg": 110.0,
                "avg_power_W": 1200.0,
                "available_payload_volume_U": 120.0,
                "orbit_alt_km": 550.0,
            },
            {
                "vendor": "Rocket Lab",
                "model": "Pioneer",
                "form_factor": "Smallsat bus",
                "dry_mass_kg": 110.0,
                "isp_s": 305.0,
                "max_prop_kg": 70.0,
                "avg_power_W": 900.0,
                "available_payload_volume_U": 80.0,
                "orbit_alt_km": 550.0,
            },
            {
                "vendor": "Impulse Space",
                "model": "Mira",
                "form_factor": "Transfer vehicle",
                "dry_mass_kg": 210.0,
                "isp_s": 325.0,
                "max_prop_kg": 160.0,
                "avg_power_W": 1400.0,
                "available_payload_volume_U": 160.0,
                "orbit_alt_km": 550.0,
            },
            {
                "vendor": "Apex",
                "model": "Aries",
                "form_factor": "Smallsat bus",
                "dry_mass_kg": 200.0,
                "isp_s": 310.0,
                "max_prop_kg": 130.0,
                "avg_power_W": 1000.0,
                "available_payload_volume_U": 140.0,
                "orbit_alt_km": 550.0,
            },
        ],
        "scenario_instances": [
            {
                "key": {"slug": "hosted_reentry", "configuration": "data_only"},
                "scenario_family": "Hosted Demonstrator",
                "active_concept": "Hosted Demonstrator",
                "mission_concept": "Hosted_IOD",
                "family_default": True,
                "batch_default": True,
                "definition_path": "data/scenarios/hosted_reentry.data_only.yaml",
                "catalogue_sources": [],
                "factory_projection": {"architecture": "hosted_cubelab_iod"},
            }
        ],
        "missions": [
            {
                "name": "Hosted_IOD",
                "architecture": "hosted_cubelab_iod",
                "payload_mass_kg": 1.4,
                "diameter_m": 0.2,
                "reentry_kit": {
                    "entry_kit_total_volume_U": 2.0,
                    "forebody": {"tps_material": "P50"},
                },
            }
        ],
    }
    path.write_text(json.dumps(payload))


def _write_architecture_budget_adapter(path: Path) -> None:
    payload = {
        "architecture_budgets": {
            "Hosted_IOD": {
                "conops_segments": [{"phase": "OnOrbit"}],
                "mass_budget": {"mass_margin_kg": 0.6},
                "power_budget": {"power_margin_fraction": 0.15},
                "pointing_budget": {"within_limits": True},
                "link_budget": {
                    "downlink_margin_dB": 10.0,
                    "uplink_margin_dB": 14.0,
                },
                "thermal_budget": {"within_limits": True},
                "volume_budget": {"evidence_quality": "CONFIRMED"},
                "entry_analysis": {
                    "stability_stable": True,
                    "expected_casualty_Ec": 4.2e-6,
                },
            },
            "Free_Flyer_Bus": {
                "conops_segments": [{"phase": "OnOrbit"}, {"phase": "Deorbit"}],
                "mass_budget": {"mass_margin_kg": -3.2},
                "power_budget": {"power_margin_fraction": -0.05},
                "pointing_budget": {"within_limits": False},
                "link_budget": {
                    "downlink_margin_dB": -1.0,
                    "uplink_margin_dB": 2.0,
                },
                "thermal_budget": {"within_limits": True},
                "volume_budget": {"evidence_quality": "ASSUMED"},
                "entry_analysis": {
                    "stability_stable": False,
                    "expected_casualty_Ec": 2.1e-4,
                },
            },
        }
    }
    path.write_text(json.dumps(payload))


def _write_architecture_comparison_mission(path: Path) -> None:
    payload = {
        "missions": [
            {
                "name": "Hosted_IOD",
                "architecture": "hosted_cubelab_iod",
                "arch_evidence": {
                    "host_mission_manifest": {"evidence_quality": "PRELIMINARY"},
                    "operator_licence": {"evidence_quality": "CONFIRMED"},
                    "programme_cost": {"evidence_quality": "CONFIRMED"},
                },
            },
            {
                "name": "Free_Flyer_Bus",
                "architecture": "free_flyer_bus",
                "arch_evidence": {
                    "deorbit_executor": {"evidence_quality": "ASSUMED"},
                    "operator_licence": {"evidence_quality": "ASSUMED"},
                    "programme_cost": {"evidence_quality": "PRELIMINARY"},
                },
            },
        ]
    }
    path.write_text(json.dumps(payload))


def test_run_summary_response_is_deterministic(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    client = TestClient(create_app(store_path))

    response_a = client.get("/api/v2/run/summary")
    response_b = client.get("/api/v2/run/summary")

    assert response_a.status_code == 200
    assert response_a.json() == response_b.json()
    payload = response_a.json()
    assert payload["result_count"] == 3
    assert payload["status_counts"]["valid"] == 1
    assert payload["status_counts"]["warning"] == 1
    assert payload["status_counts"]["blocked"] == 1
    assert payload["warning_count"] == 1


def test_root_and_healthz_endpoints_report_service_liveness(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    client = TestClient(create_app(store_path))

    root = client.get("/")
    health = client.get("/healthz")

    assert root.status_code == 200
    assert root.json()["service"] == "Lumai Platform API"
    assert root.json()["status"] == "ok"
    assert root.json()["summary_endpoint"] == "/api/v2/run/summary"
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}


def test_scenario_select_rebuilds_result_store(monkeypatch, tmp_path: Path) -> None:
    from process.platform.api import app as api_app_module
    from process.platform.api.routers import scenario as api_scenario_routes

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            assert selection["scenario_slug"] == "upper_stage_entry_demo"
            assert selection["scenario_configuration"] == "nominal"
            store = ResultStore(
                run_metadata={
                    "selected_architecture": "stage_ride",
                    "selected_concept": "Upper-stage Demonstrator",
                },
                stack_metadata={"name": "default"},
            )
            store.add(
                AnalysisResultRecord(
                    id="mission.orbital_lifetime",
                    module_id="mission.orbital_lifetime.low",
                    status=AnalysisStatus.valid,
                )
            )
            return store

    monkeypatch.setattr(
        api_scenario_routes,
        "selection_for_scenario_family",
        lambda concept, **_: {
            "scenario_slug": "upper_stage_entry_demo",
            "scenario_configuration": "nominal",
        },
    )
    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)

    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    client = TestClient(create_app(result_store_path=store_path))

    response = client.post(
        "/api/v2/scenario/select", params={"concept": "Upper-stage Demonstrator"}
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["run_metadata"]["selected_concept"] == "Upper-stage Demonstrator"
    assert payload["schema_version"] == "2.0"
    assert "selected_architecture" not in payload["run_metadata"]
    assert payload["result_count"] == 1

    persisted = ResultStore.load_json(store_path)
    assert persisted.run_metadata["selected_concept"] == "Upper-stage Demonstrator"


def test_scenario_select_v2_resolves_accepted_controlled_return_after_synthetic_siblings(
    monkeypatch, tmp_path: Path
) -> None:
    """The accepted recovery label remains directly selectable without a scenario key."""
    from process.platform.api import app as api_app_module

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            assert selection["scenario_slug"] == "hosted_reentry"
            assert selection["scenario_configuration"] == "controlled_land_recovery"
            return ResultStore(
                run_metadata={"selected_concept": "Hosted Demonstrator Return"},
                stack_metadata={"name": "default"},
            )

    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    client = TestClient(create_app(result_store_path=store_path))

    response = client.post(
        "/api/v2/scenario/select", params={"concept": "Hosted Demonstrator Return"}
    )

    assert response.status_code == 200
    assert response.json()["run_metadata"]["selected_concept"] == "Hosted Demonstrator Return"


def test_scenario_select_v2_accepts_targeting_configuration_with_its_family(
    monkeypatch, tmp_path: Path
) -> None:
    """A family plus an explicit configuration selects a reviewed recovery package."""
    from process.platform.api import app as api_app_module

    package_concept = "Hosted Demonstrator Return — Koonibba targeting (synthetic)"

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            assert {
                key: selection[key]
                for key in ("scenario_slug", "scenario_configuration")
            } == {
                "scenario_slug": "hosted_reentry",
                "scenario_configuration": "controlled_recovery_koonibba_targeting_synthetic",
            }
            return ResultStore(
                run_metadata={"selected_concept": package_concept},
                stack_metadata={"name": "default"},
            )

    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    client = TestClient(create_app(result_store_path=store_path))

    response = client.post(
        "/api/v2/scenario/select",
        params={
            "concept": "Hosted Demonstrator Return",
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "controlled_recovery_koonibba_targeting_synthetic",
        },
    )

    assert response.status_code == 200
    assert response.json()["run_metadata"]["selected_concept"] == package_concept


def test_scenario_select_uses_cached_result_for_identical_selection(
    monkeypatch, tmp_path: Path
) -> None:
    from process.platform.api import app as api_app_module
    from process.platform.api.routers import scenario as api_scenario_routes

    run_calls = {"count": 0}

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            run_calls["count"] += 1
            assert selection["scenario_slug"] == "hosted_reentry"
            assert selection["scenario_configuration"] == "data_only"
            store = ResultStore(
                run_metadata={
                    "selected_architecture": "hosted_cubelab_iod",
                    "selected_concept": "Hosted_IOD",
                },
                stack_metadata={"name": "default"},
            )
            store.add(
                AnalysisResultRecord(
                    id="mission.orbital_lifetime",
                    module_id="mission.orbital_lifetime.low",
                    status=AnalysisStatus.valid,
                )
            )
            return store

    monkeypatch.setattr(
        api_scenario_routes,
        "selection_for_scenario_family",
        lambda concept, **_: {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)

    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    params = {
        "concept": "Hosted Demonstrator",
        "launch_vehicle": "Falcon 9 Transporter",
        "host_platform_key": "EnduroSat::8U Platform + IFM Nano",
        "entry_tps_fidelity": "conduction_constant_property",
        "selected_tps_material": "P50",
    }
    first = client.post("/api/v2/scenario/select", params=params)
    second = client.post("/api/v2/scenario/select", params=params)

    assert first.status_code == 200
    assert second.status_code == 200
    assert run_calls["count"] == 1
    assert first.json()["run_metadata"]["scenario_select_cache"]["hit"] is False
    assert second.json()["run_metadata"]["scenario_select_cache"]["hit"] is True


def test_scenario_select_v2_forwards_irv_propulsion_choice(
    monkeypatch, tmp_path: Path
) -> None:
    """The primary UI must not silently drop the IRV propulsion trade input."""
    from process.platform.api import app as api_app_module

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            assert selection["scenario_slug"] == "integrated_return_vehicle"
            assert selection["scenario_configuration"] == "replaceable_tps"
            assert selection["selected_propulsion_system_key"] == "enpulsion_nexus_dual"
            return ResultStore(
                run_metadata={"selected_concept": "Integrated Return Vehicle"},
                stack_metadata={"name": "default"},
            )

    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    client = TestClient(create_app(result_store_path=store_path))

    response = client.post(
        "/api/v2/scenario/select",
        params={
            "concept": "Integrated Return Vehicle",
            "scenario_slug": "integrated_return_vehicle",
            "scenario_configuration": "replaceable_tps",
            "propulsion_system_key": "enpulsion_nexus_dual",
        },
    )

    assert response.status_code == 200


def test_scenario_select_accepts_requirement_envelope_override(
    monkeypatch, tmp_path: Path
) -> None:
    from process.platform.api import app as api_app_module
    from process.platform.api.routers import scenario as api_scenario_routes

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            assert selection["scenario_slug"] == "hosted_reentry"
            assert selection["selected_requirement_envelope"] == "strict_37±1"
            store = ResultStore(
                run_metadata={
                    "selected_architecture": "hosted_cubelab_iod",
                    "selected_concept": "Hosted_IOD",
                },
                stack_metadata={"name": "default"},
            )
            store.add(
                AnalysisResultRecord(
                    id="mission.orbital_lifetime",
                    module_id="mission.orbital_lifetime.low",
                    status=AnalysisStatus.valid,
                )
            )
            return store

    monkeypatch.setattr(
        api_scenario_routes,
        "selection_for_scenario_family",
        lambda concept, **_: {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)

    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.post(
        "/api/v2/scenario/select",
        params={
            "concept": "Hosted Demonstrator",
            "requirement_envelope": "strict_37±1",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["run_metadata"]["selected_requirement_envelope"] == "strict_37±1"
    assert "strict_37±1" in payload["run_metadata"]["available_requirement_envelopes"]


def test_scenario_select_accepts_mission_spec_requirement_envelope_sentinel(
    monkeypatch, tmp_path: Path
) -> None:
    from process.platform.api import app as api_app_module
    from process.platform.api.routers import scenario as api_scenario_routes

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            assert selection["scenario_slug"] == "hosted_reentry"
            assert selection["selected_requirement_envelope"] == "mission-spec"
            store = ResultStore(
                run_metadata={
                    "selected_architecture": "hosted_cubelab_iod",
                    "selected_concept": "Hosted_IOD",
                },
                stack_metadata={"name": "default"},
            )
            store.add(
                AnalysisResultRecord(
                    id="mission.orbital_lifetime",
                    module_id="mission.orbital_lifetime.low",
                    status=AnalysisStatus.valid,
                )
            )
            return store

    monkeypatch.setattr(
        api_scenario_routes,
        "selection_for_scenario_family",
        lambda concept, **_: {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)

    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.post(
        "/api/v2/scenario/select",
        params={
            "concept": "Hosted Demonstrator",
            "requirement_envelope": "mission-spec",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["run_metadata"]["selected_requirement_envelope"] == "mission-spec"
    assert "mission-spec" not in payload["run_metadata"]["available_requirement_envelopes"]


def test_scenario_select_accepts_thermal_fidelity_override(
    monkeypatch, tmp_path: Path
) -> None:
    from process.platform.api import app as api_app_module
    from process.platform.api.routers import scenario as api_scenario_routes

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            assert selection["scenario_slug"] == "hosted_reentry"
            assert selection["thermal_fidelity"] == "analytic_orbital_flux"
            store = ResultStore(
                run_metadata={
                    "selected_architecture": "hosted_cubelab_iod",
                    "selected_concept": "Hosted_IOD",
                },
                stack_metadata={"name": "default"},
            )
            store.add(
                AnalysisResultRecord(
                    id="mission.orbital_lifetime",
                    module_id="mission.orbital_lifetime.low",
                    status=AnalysisStatus.valid,
                )
            )
            return store

    monkeypatch.setattr(
        api_scenario_routes,
        "selection_for_scenario_family",
        lambda concept, **_: {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)

    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.post(
        "/api/v2/scenario/select",
        params={
            "concept": "Hosted Demonstrator",
            "thermal_fidelity": "analytic_orbital_flux",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["run_metadata"]["selected_thermal_fidelity"] == "analytic_orbital_flux"
    assert (
        "analytic_orbital_flux"
        in payload["run_metadata"]["available_thermal_fidelities"]
    )


def test_scenario_select_rejects_legacy_synthesized_requirement_envelope(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.post(
        "/api/v2/scenario/select",
        params={
            "concept": "Hosted Demonstrator",
            "requirement_envelope": "legacy_synthesized",
        },
    )

    assert response.status_code == 400
    detail = response.json().get("detail")
    assert isinstance(detail, str)
    assert "unknown requirement envelope" in detail


def test_scenario_select_rejects_unknown_requirement_envelope(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.post(
        "/api/v2/scenario/select",
        params={
            "concept": "Hosted Demonstrator",
            "requirement_envelope": "unknown-envelope",
        },
    )

    assert response.status_code == 400
    detail = response.json().get("detail")
    assert isinstance(detail, str)
    assert "unknown requirement envelope" in detail


def test_scenario_select_cache_is_partitioned_by_requirement_envelope(
    monkeypatch, tmp_path: Path
) -> None:
    from process.platform.api import app as api_app_module
    from process.platform.api.routers import scenario as api_scenario_routes

    run_calls = {"count": 0}

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            run_calls["count"] += 1
            store = ResultStore(
                run_metadata={
                    "selected_architecture": "hosted_cubelab_iod",
                    "selected_concept": "Hosted_IOD",
                },
                stack_metadata={"name": "default"},
            )
            store.add(
                AnalysisResultRecord(
                    id="mission.orbital_lifetime",
                    module_id="mission.orbital_lifetime.low",
                    status=AnalysisStatus.valid,
                )
            )
            return store

    monkeypatch.setattr(
        api_scenario_routes,
        "selection_for_scenario_family",
        lambda concept, **_: {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)

    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    strict_first = client.post(
        "/api/v2/scenario/select",
        params={"concept": "Hosted Demonstrator", "requirement_envelope": "strict_37±1"},
    )
    relaxed = client.post(
        "/api/v2/scenario/select",
        params={"concept": "Hosted Demonstrator", "requirement_envelope": "relaxed_survival_72h"},
    )
    strict_second = client.post(
        "/api/v2/scenario/select",
        params={"concept": "Hosted Demonstrator", "requirement_envelope": "strict_37±1"},
    )

    assert strict_first.status_code == 200
    assert relaxed.status_code == 200
    assert strict_second.status_code == 200
    assert run_calls["count"] == 2
    assert strict_first.json()["run_metadata"]["scenario_select_cache"]["hit"] is False
    assert relaxed.json()["run_metadata"]["scenario_select_cache"]["hit"] is False
    assert strict_second.json()["run_metadata"]["scenario_select_cache"]["hit"] is True


def test_run_summary_includes_launch_and_host_options(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/run/summary")

    assert response.status_code == 200
    payload = response.json()
    run_metadata = payload["run_metadata"]
    assert isinstance(run_metadata["available_launch_vehicles"], list)
    assert "Falcon 9 Transporter" in run_metadata["available_launch_vehicles"]
    assert run_metadata["selected_launch_vehicle"] in run_metadata["available_launch_vehicles"]
    assert run_metadata["selected_launch_provider"] in {"SpaceX", "RocketLab", "Exolaunch"}
    assert isinstance(run_metadata["available_launch_providers"], list)
    assert "SpaceX" in run_metadata["available_launch_providers"]
    assert "RocketLab" in run_metadata["available_launch_providers"]
    assert isinstance(run_metadata["available_host_platforms"], list)
    host_keys = {
        item.get("key")
        for item in run_metadata["available_host_platforms"]
        if isinstance(item, dict)
    }
    assert "EnduroSat::8U Platform + IFM Nano" in host_keys
    assert run_metadata["selected_host_platform_key"] in host_keys
    assert run_metadata["available_entry_tps_fidelity_methods"] == [
        "engineering_correlation",
        "engineering_penetration_heuristic",
        "conduction_constant_property",
        "dec_braun_decomposing",
        "cma_charring",
    ]
    assert run_metadata["available_tps_materials"] == ["HARLEM", "ZURAM", "ASTERM", "P50"]
    assert run_metadata["selected_tps_material"] == "P50"
    assert run_metadata["selected_entry_tps_fidelity"] in {
        "engineering_correlation",
        "engineering_penetration_heuristic",
        "conduction_constant_property",
        "dec_braun_decomposing",
        "cma_charring",
    }
    assert isinstance(run_metadata["available_requirement_envelopes"], list)
    assert "strict_37±1" in run_metadata["available_requirement_envelopes"]
    assert "nominal_37±2" in run_metadata["available_requirement_envelopes"]
    assert run_metadata["selected_requirement_envelope"] == "mission-spec"
    assert run_metadata["selected_requirement_envelope_display_name"] == "Mission spec"
    assert run_metadata["selected_requirement_envelope_provenance"] in {
        "mission_declared",
        "mission_derived",
    }
    assert isinstance(run_metadata["available_thermal_fidelities"], list)
    assert "asserted_profile" in run_metadata["available_thermal_fidelities"]
    assert "analytic_orbital_flux" in run_metadata["available_thermal_fidelities"]
    assert run_metadata["selected_thermal_fidelity"] in {
        "asserted_profile",
        "analytic_orbital_flux",
    }
    assert isinstance(run_metadata["analysis_stack"], dict)
    assert run_metadata["analysis_stack"]["name"] == "default"
    assert run_metadata["analysis_stack"]["uq_mode_default"] == "distribution"
    assert run_metadata["analysis_stack"]["thermal_fidelity"] in {
        "asserted_profile",
        "analytic_orbital_flux",
    }


def test_run_summary_normalizes_legacy_requirement_envelope_selection(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    store = ResultStore(
        run_metadata={
            "selected_architecture": "hosted_cubelab_iod",
            "selected_concept": "Hosted_IOD",
            "selected_requirement_envelope": "legacy_synthesized",
        },
        stack_metadata={"name": "default"},
    )
    store.add(
        AnalysisResultRecord(
            id="mission.orbital_lifetime",
            module_id="mission.orbital_lifetime.low",
            status=AnalysisStatus.valid,
        )
    )
    store.write_json(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/run/summary")

    assert response.status_code == 200
    run_metadata = response.json()["run_metadata"]
    assert run_metadata["selected_requirement_envelope"] == "mission-spec"
    assert "legacy_synthesized" not in run_metadata["available_requirement_envelopes"]


def test_run_summary_normalizes_mission_derived_requirement_envelope_selection(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    store = ResultStore(
        run_metadata={
            "selected_architecture": "hosted_cubelab_iod",
            "selected_concept": "Hosted_IOD",
            "selected_requirement_envelope": "mission_derived",
        },
        stack_metadata={"name": "default"},
    )
    store.add(
        AnalysisResultRecord(
            id="mission.orbital_lifetime",
            module_id="mission.orbital_lifetime.low",
            status=AnalysisStatus.valid,
        )
    )
    store.write_json(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/run/summary")

    assert response.status_code == 200
    run_metadata = response.json()["run_metadata"]
    assert run_metadata["selected_requirement_envelope"] == "mission-spec"
    assert "mission_derived" not in run_metadata["available_requirement_envelopes"]


def test_run_summary_filters_host_platform_options_for_free_flyer_architecture(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    store = ResultStore.load_json(store_path)
    store.run_metadata["scenario_parameter_controls"] = [
        {"selection_field": "selected_host_platform_key"}
    ]
    store.write_json(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/run/summary")

    assert response.status_code == 200
    run_metadata = response.json()["run_metadata"]
    host_options = run_metadata["available_host_platforms"]
    assert isinstance(host_options, list)
    assert len(host_options) > 0

    host_keys = {
        item.get("key")
        for item in host_options
        if isinstance(item, dict)
    }
    source_blocks = {
        item.get("source_block")
        for item in host_options
        if isinstance(item, dict)
    }
    assert "Rocket Lab::Photon" in host_keys
    assert "Rocket Lab::Pioneer" in host_keys
    assert "Impulse Space::Mira" in host_keys
    assert "Apex::Aries" in host_keys
    assert "EnduroSat::8U Platform + IFM Nano" not in host_keys
    assert source_blocks == {"spacecraft_bus_options"}
    assert run_metadata["selected_host_platform_key"] in host_keys


def test_scenario_select_accepts_launch_and_host_overrides(monkeypatch, tmp_path: Path) -> None:
    from process.platform.api import app as api_app_module
    from process.platform.api.routers import scenario as api_scenario_routes

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            assert selection["scenario_slug"] == "hosted_reentry"
            assert selection["selected_launch_vehicle"] == "Falcon 9 Transporter"
            assert selection["selected_launch_provider"] == "RocketLab"
            assert selection["selected_host_platform_key"] == "EnduroSat::8U Platform + IFM Nano"
            assert selection["entry_tps_fidelity"] == "conduction_constant_property"
            assert selection["selected_tps_material"] == "P50"
            store = ResultStore(
                run_metadata={
                    "selected_architecture": "hosted_cubelab_iod",
                    "selected_concept": "Hosted_IOD",
                    "scenario_parameter_controls": [
                        {"selection_field": "selected_host_platform_key"}
                    ],
                },
                stack_metadata={"name": "default"},
            )
            store.add(
                AnalysisResultRecord(
                    id="mission.orbital_lifetime",
                    module_id="mission.orbital_lifetime.low",
                    status=AnalysisStatus.valid,
                )
            )
            return store

    monkeypatch.setattr(
        api_scenario_routes,
        "selection_for_scenario_family",
        lambda concept, **_: {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)

    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.post(
        "/api/v2/scenario/select",
        params={
            "concept": "Hosted Demonstrator",
            "launch_vehicle": "Falcon 9 Transporter",
            "launch_provider": "RocketLab",
            "host_platform_key": "EnduroSat::8U Platform + IFM Nano",
            "entry_tps_fidelity": "dec_braun_approximate",
            "selected_tps_material": "p50",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["run_metadata"]["selected_concept"] == "Hosted_IOD"
    assert payload["run_metadata"]["selected_launch_vehicle"] == "Falcon 9 Transporter"
    assert payload["run_metadata"]["selected_launch_provider"] == "SpaceX"
    assert (
        payload["run_metadata"]["selected_host_platform_key"]
        == "EnduroSat::8U Platform + IFM Nano"
    )
    assert payload["run_metadata"]["selected_entry_tps_fidelity"] == "conduction_constant_property"
    assert payload["run_metadata"]["selected_tps_material"] == "P50"


def test_scenario_select_uses_stack_defaults_when_inputs_omitted(
    monkeypatch, tmp_path: Path
) -> None:
    from process.platform.api import app as api_app_module
    from process.platform.api.routers import scenario as api_scenario_routes

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            assert selection["scenario_slug"] == "hosted_reentry"
            assert selection["entry_tps_fidelity"] == "conduction_constant_property"
            assert selection["selected_tps_material"] == "HARLEM"
            store = ResultStore(
                run_metadata={
                    "selected_architecture": "hosted_cubelab_iod",
                    "selected_concept": "Hosted_IOD",
                },
                stack_metadata={
                    "name": "test stack",
                    "selection_defaults": {
                        "uq_mode": "range",
                        "entry_tps_fidelity": "conduction_constant_property",
                        "selected_tps_material": "HARLEM",
                    },
                },
            )
            store.add(
                AnalysisResultRecord(
                    id="mission.orbital_lifetime",
                    module_id="mission.orbital_lifetime.low",
                    status=AnalysisStatus.valid,
                )
            )
            return store

    monkeypatch.setattr(
        api_scenario_routes,
        "selection_for_scenario_family",
        lambda concept, **_: {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)

    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    stack_path = tmp_path / "stack.yaml"
    _write_stack_with_selection_defaults(
        stack_path,
        uq_mode="range",
        entry_tps_fidelity="conduction_constant_property",
        selected_tps_material="HARLEM",
    )
    client = TestClient(
        create_app(
            result_store_path=store_path,
            mission_path=mission_path,
            stack_path=stack_path,
        )
    )

    response = client.post("/api/v2/scenario/select", params={"concept": "Hosted Demonstrator"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["run_metadata"]["selected_entry_tps_fidelity"] == "conduction_constant_property"
    assert payload["run_metadata"]["selected_tps_material"] == "HARLEM"
    assert payload["run_metadata"]["analysis_stack"]["uq_mode_default"] == "range"


def test_scenario_select_accepts_l2_tps_method(monkeypatch, tmp_path: Path) -> None:
    from process.platform.api import app as api_app_module
    from process.platform.api.routers import scenario as api_scenario_routes

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            assert selection["scenario_slug"] == "hosted_reentry"
            assert selection["entry_tps_fidelity"] == "dec_braun_decomposing"
            assert selection["selected_tps_material"] == "HARLEM"
            store = ResultStore(
                run_metadata={
                    "selected_architecture": "hosted_cubelab_iod",
                    "selected_concept": "Hosted_IOD",
                },
                stack_metadata={"name": "default"},
            )
            store.add(
                AnalysisResultRecord(
                    id="mission.orbital_lifetime",
                    module_id="mission.orbital_lifetime.low",
                    status=AnalysisStatus.valid,
                )
            )
            return store

    monkeypatch.setattr(
        api_scenario_routes,
        "selection_for_scenario_family",
        lambda concept, **_: {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)

    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.post(
        "/api/v2/scenario/select",
        params={
            "concept": "Hosted Demonstrator",
            "entry_tps_fidelity": "dec_braun_decomposing",
            "selected_tps_material": "harlem",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["run_metadata"]["selected_entry_tps_fidelity"] == "dec_braun_decomposing"
    assert payload["run_metadata"]["selected_tps_material"] == "HARLEM"


def test_scenario_select_accepts_l3_external_tps_method(monkeypatch, tmp_path: Path) -> None:
    from process.platform.api import app as api_app_module
    from process.platform.api.routers import scenario as api_scenario_routes

    class _StubRunner:
        def run(self, mission_path: Path, stack_path: Path, selection: dict) -> ResultStore:
            assert selection["scenario_slug"] == "hosted_reentry"
            assert selection["entry_tps_fidelity"] == "cma_charring"
            assert selection["selected_tps_material"] == "HARLEM"
            store = ResultStore(
                run_metadata={
                    "selected_architecture": "hosted_cubelab_iod",
                    "selected_concept": "Hosted_IOD",
                },
                stack_metadata={"name": "default"},
            )
            store.add(
                AnalysisResultRecord(
                    id="mission.entry_tps",
                    module_id="mission.entry_tps.low",
                    status=AnalysisStatus.blocked,
                    values={
                        "fidelity_method": "cma_charring",
                        "fidelity_rung": "L3",
                        "external_adapter_status": "not_configured",
                    },
                )
            )
            return store

    monkeypatch.setattr(
        api_scenario_routes,
        "selection_for_scenario_family",
        lambda concept, **_: {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only"},
    )
    monkeypatch.setattr(api_app_module, "PlatformRunner", _StubRunner)

    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.post(
        "/api/v2/scenario/select",
        params={
            "concept": "Hosted Demonstrator",
            "entry_tps_fidelity": "cma_charring",
            "selected_tps_material": "HARLEM",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["run_metadata"]["selected_entry_tps_fidelity"] == "cma_charring"
    assert payload["run_metadata"]["selected_tps_material"] == "HARLEM"


def test_modules_endpoint_groups_results_by_module(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    client = TestClient(create_app(store_path))

    response = client.get("/api/v2/modules")

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 3
    assert payload["modules"][0]["module_id"] == "mission.visibility_contact_windows.low"
    assert payload["modules"][0]["result_ids"] == ["mission.visibility_contact_windows"]
    assert client.get("/api/v2/modules").json() == payload


def test_results_endpoint_supports_module_and_status_filters(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    client = TestClient(create_app(store_path))

    by_module = client.get(
        "/api/v2/results",
        params={"module_id": "system.comms_link_margin.low"},
    )
    by_status = client.get("/api/v2/results", params={"status": "blocked"})

    assert by_module.status_code == 200
    assert by_module.json()["count"] == 1
    assert by_module.json()["results"][0]["id"] == "system.comms_link_margin"
    assert by_status.status_code == 200
    assert by_status.json()["count"] == 1
    assert by_status.json()["results"][0]["id"] == "regulatory.debris_lifetime"
    assert client.get("/api/v2/results", params={"status": "blocked"}).json() == by_status.json()


def test_result_by_id_returns_404_for_unknown_result(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    client = TestClient(create_app(store_path))

    response = client.get("/api/v2/results/missing.result")

    assert response.status_code == 404
    assert response.json()["detail"] == "result not found: missing.result"
    assert client.get("/api/v2/results/missing.result").json() == response.json()


def test_closure_endpoint_returns_domain_rollup_and_blockers(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    store = ResultStore.load_json(store_path)
    store.run_metadata["selected_scenario"] = {
        "slug": "hosted_reentry",
        "configuration": "data_only",
    }
    store.run_metadata["selected_scenario_content_hash"] = "a" * 64
    store.write_json(store_path)
    client = TestClient(create_app(store_path))

    response = client.get("/api/v2/closure")

    assert response.status_code == 200
    payload = response.json()
    assert payload["gate_name"] == "SRR Concept Carry-Forward"
    assert "carry-forward gate" in payload["gate_definition"]
    assert payload["run_context"]["kind"] == "active_workspace"
    assert payload["run_context"]["scenario_key"] == "hosted_reentry"
    assert payload["run_context"]["scenario_configuration"] == "data_only"
    assert payload["controlled_return"] is None
    assert payload["gate_conclusion"] == {
        "status": "blocked",
        "verdict": "HOLD",
        "confidence": "low",
        "open_domain_count": 3,
        "blocker_count": 1,
        "controlling_domain": "safety_reg",
        "controlling_result_id": "regulatory.debris_lifetime",
        "controlling_driver": (
            "Blocked result with no explicit warning text. "
            "Resolve dependency chain and rerun."
        ),
        "controlled_return_status": None,
        "controlled_return_result_id": None,
        "controlled_return_driver": None,
        "domain_statuses": {
            "mission": "valid",
            "system": "warning",
            "safety_reg": "blocked",
            "programme": "not_run",
        },
    }
    assert payload["result_count"] == 3
    assert payload["blockers"] == ["regulatory.debris_lifetime"]
    assert payload["blocker_details"][0]["result_id"] == "regulatory.debris_lifetime"
    assert payload["blocker_details"][0]["status"] == "blocked"
    detail_results = {row["result_id"] for row in payload["driver_details"]}
    assert "regulatory.debris_lifetime" in detail_results
    assert "system.comms_link_margin" in detail_results
    mission_insight = {
        row["domain"]: row for row in payload["domain_insights"]
    }["mission"]
    assert mission_insight["top_driver"] == "No open drivers."
    system_insight = {
        row["domain"]: row for row in payload["domain_insights"]
    }["system"]
    assert system_insight["top_status"] == "warning"
    assert "margin under threshold" in system_insight["top_driver"]
    domains = {row["domain"]: row for row in payload["domains"]}
    assert domains["mission"]["valid"] == 1
    assert domains["system"]["warning"] == 1
    assert domains["regulatory"]["blocked"] == 1
    assert "architecture_summaries" in payload


def test_closure_gate_ignores_blockers_outside_its_scoped_domains(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    store = ResultStore.load_json(store_path)
    store.add(
        AnalysisResultRecord(
            id="experimental.unpromoted_result",
            module_id="experimental.unpromoted_result.low",
            status=AnalysisStatus.blocked,
            warnings=["exploratory evidence must not control the active gate"],
        )
    )
    store.add(
        AnalysisResultRecord(
            id="mission.entry_descent_v2.runs.edr-child.summary.reentry_cubesat",
            module_id="mission.entry_descent_v2.atomic_materialization",
            status=AnalysisStatus.blocked,
            provenance={
                "run_context": {
                    "kind": "exploratory_child",
                    "run_id": "edr-child",
                    "scenario_key": "hosted_reentry",
                    "scenario_configuration": None,
                    "body_id": "reentry_cubesat",
                    "parent_run_id": None,
                    "selection_digest": "a" * 64,
                    "dependency_digests": ["b" * 64],
                }
            },
        )
    )
    store.write_json(store_path)
    client = TestClient(create_app(store_path))

    response = client.get("/api/v2/closure")

    assert response.status_code == 200
    payload = response.json()
    assert payload["blockers"] == ["regulatory.debris_lifetime"]
    assert payload["gate_conclusion"]["blocker_count"] == 1
    assert payload["result_count"] == 3
    assert {row["domain"]: row["total"] for row in payload["domains"]} == {
        "mission": 1,
        "regulatory": 1,
        "system": 1,
    }
    assert all(
        row["result_id"] != "experimental.unpromoted_result"
        for row in payload["blocker_details"]
    )


def test_closure_endpoint_returns_architecture_comparison_summaries(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_architecture_comparison_mission(mission_path)
    _write_architecture_budget_adapter(tmp_path / "whiteboard_export.platform_adapter.json")
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/closure")

    assert response.status_code == 200
    payload = response.json()
    by_arch = {
        row["architecture"]: row for row in payload.get("architecture_summaries", [])
    }
    assert "Hosted_IOD" in by_arch
    assert "Free_Flyer_Bus" in by_arch
    assert by_arch["Free_Flyer_Bus"]["selected"] is True
    assert by_arch["Hosted_IOD"]["selected"] is False
    assert by_arch["Hosted_IOD"]["mission_status"] != "not_run"
    assert by_arch["Hosted_IOD"]["system_status"] == "valid"
    assert by_arch["Free_Flyer_Bus"]["system_status"] in {"warning", "failed"}
    assert by_arch["Hosted_IOD"]["payload_triad"]["evidence_level"] == "screening"
    assert by_arch["Hosted_IOD"]["payload_triad"]["payload_deferred"] is False
    assert by_arch["Hosted_IOD"]["payload_triad"]["science_deferred"] is False
    assert by_arch["Hosted_IOD"]["payload_triad"]["bus"] == "CLOSED"
    assert by_arch["Hosted_IOD"]["payload_triad"]["payload"] in {"OPEN", "INFEASIBLE", "CLOSED"}
    assert by_arch["Hosted_IOD"]["payload_triad"]["science"] in {"OPEN", "INFEASIBLE", "CLOSED", "NA"}
    assert by_arch["Free_Flyer_Bus"]["payload_triad"]["bus"] == "OPEN"
    assert (
        "screening-level comparative evidence"
        in by_arch["Hosted_IOD"]["note"]
    )


def test_primary_closure_board_lists_only_the_four_standalone_scenarios() -> None:
    fixture_store = Path(
        "tests/fixtures/mission_scenarios/platform_result_bus_capsule_pioneer.json"
    )
    client = TestClient(create_app(result_store_path=fixture_store))

    response = client.get("/api/v2/closure")

    assert response.status_code == 200
    controlled_return = response.json()["controlled_return"]
    assert controlled_return["recovery_zone_ref"] == "open:koonibba_region_australia"
    assert (
        controlled_return["recovery"]["area_id"]
        == controlled_return["recovery_zone_ref"]
    )
    assert [
        row["architecture"] for row in response.json()["architecture_summaries"]
    ] == [
        "Hosted Demonstrator",
            "Upper-stage Demonstrator",
        "Bus + Capsule Return",
        "Integrated Return Vehicle",
    ]


def test_closure_architecture_selected_payload_triad_matches_payload_board_verdict(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_architecture_comparison_mission(mission_path)
    _write_architecture_budget_adapter(tmp_path / "whiteboard_export.platform_adapter.json")
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    closure_response = client.get("/api/v2/closure")
    payload_response = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "nominal"})

    assert closure_response.status_code == 200
    assert payload_response.status_code == 200
    closure_payload = closure_response.json()
    payload_board = payload_response.json()["verdict"]

    by_arch = {
        row["architecture"]: row for row in closure_payload.get("architecture_summaries", [])
    }
    selected_row = by_arch["Hosted_IOD"]
    deferred_row = by_arch["Free_Flyer_Bus"]
    triad = selected_row["payload_triad"]
    assert selected_row["selected"] is True
    assert triad["bus"] == payload_board["bus"]
    assert triad["payload"] == payload_board["payload"]
    assert triad["science"] == payload_board["science"]
    assert triad["evidence_level"] == "full"
    assert triad["payload_deferred"] is False
    assert triad["science_deferred"] is False
    assert deferred_row["payload_triad"]["evidence_level"] == "screening"
    assert deferred_row["payload_triad"]["payload_deferred"] is False
    assert deferred_row["payload_triad"]["science_deferred"] is False
    assert deferred_row["payload_triad"]["payload"] in {"OPEN", "INFEASIBLE", "CLOSED"}
    assert deferred_row["payload_triad"]["science"] in {"OPEN", "INFEASIBLE", "CLOSED", "NA"}
    assert deferred_row["payload_triad"]["bus"] in {"OPEN", "INFEASIBLE"}


def test_payload_bus_verdict_excludes_payload_thermal_failure_from_rollup(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    store = ResultStore(
        run_metadata={
            "selected_architecture": "hosted_cubelab_iod",
            "selected_concept": "Hosted_IOD",
        },
        stack_metadata={"name": "default"},
    )
    store.add(
        AnalysisResultRecord(
            id="system.mass_budget",
            module_id="system.mass_budget.low",
            status=AnalysisStatus.valid,
        )
    )
    store.add(
        AnalysisResultRecord(
            id="system.power_budget",
            module_id="system.power_budget.low",
            status=AnalysisStatus.valid,
        )
    )
    store.add(
        AnalysisResultRecord(
            id="system.pointing_budget",
            module_id="system.pointing_budget.low",
            status=AnalysisStatus.valid,
        )
    )
    store.add(
        AnalysisResultRecord(
            id="system.comms_link_margin",
            module_id="system.comms_link_margin.low",
            status=AnalysisStatus.valid,
        )
    )
    store.add(
        AnalysisResultRecord(
            id="mission.deorbit_disposal",
            module_id="mission.deorbit_disposal.low",
            status=AnalysisStatus.valid,
        )
    )
    store.add(
        AnalysisResultRecord(
            id="system.payload_thermal_control",
            module_id="system.payload_thermal_control.low",
            status=AnalysisStatus.failed,
            warnings=["payload thermal-control closure failed"],
        )
    )
    store.write_json(store_path)

    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "nominal"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["verdict"]["bus"] == "CLOSED"
    assert any(
        "payload thermal-control closure failed" in action
        for action in payload["open_actions"]
    )


def test_endpoints_return_503_when_result_store_is_missing(tmp_path: Path) -> None:
    store_path = tmp_path / "missing.json"
    client = TestClient(create_app(store_path))

    response = client.get("/api/v2/run/summary")

    assert response.status_code == 503
    assert "Run `make run-platform`" in response.json()["detail"]


def test_plot_endpoints_return_plotly_figure_payloads(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    groundtrack = client.get("/api/v2/plots/mission/groundtrack")
    entry = client.get("/api/v2/plots/mission/entry-profile", params={"mode": "distribution"})
    trajectory_story = client.get(
        "/api/v2/plots/mission/trajectory-story",
        params={"mode": "sensitivity"},
    )
    dispersion = client.get("/api/v2/plots/safety/reentry-dispersion")

    assert groundtrack.status_code == 200
    assert groundtrack.json()["plot_id"] == "mission.groundtrack"
    assert "data" in groundtrack.json()["figure"]
    assert "layout" in groundtrack.json()["figure"]

    assert entry.status_code == 200
    assert entry.json()["mode"] == "distribution"
    assert entry.json()["plot_id"] == "mission.entry_profile"
    assert "data" in entry.json()["figure"]
    assert any(
        "Corridor FPA ordering" in note
        for note in entry.json().get("notes", [])
    )
    assert any(
        "Interpretation note: for negative entry FPA values" in note
        for note in entry.json().get("notes", [])
    )

    assert trajectory_story.status_code == 200
    assert trajectory_story.json()["plot_id"] == "mission.trajectory_story"
    assert trajectory_story.json()["mode"] == "sensitivity"
    assert "data" in trajectory_story.json()["figure"]
    assert "layout" in trajectory_story.json()["figure"]
    trajectory_layout = trajectory_story.json()["figure"]["layout"]
    assert trajectory_layout["height"] >= 1200
    assert trajectory_layout["margin"]["r"] >= 90

    assert dispersion.status_code == 200
    assert dispersion.json()["plot_id"] == "safety.reentry_dispersion"
    assert "data" in dispersion.json()["figure"]


def test_trajectory_story_ignores_unbound_monte_carlo_file(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store = ResultStore.load_json(store_path)
    dispersion = store.require("safety.reentry_dispersion")
    for field in (
        "north_offsets_m",
        "east_offsets_m",
        "lat_offsets_m",
        "lon_offsets_m",
    ):
        dispersion.values.pop(field, None)
    store.write_json(store_path)
    _write_plot_datasets(tmp_path)
    assert (tmp_path / "monte_carlo.parquet").is_file()

    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(
        create_app(result_store_path=store_path, mission_path=mission_path)
    )

    response = client.get(
        "/api/v2/plots/mission/trajectory-story",
        params={"mode": "distribution"},
    )

    assert response.status_code == 200
    payload = response.json()
    trace_names = {
        trace.get("name")
        for trace in payload["figure"]["data"]
        if isinstance(trace, dict)
    }
    assert "Touchdown samples" not in trace_names
    assert not any(
        isinstance(name, str) and name.endswith("σ ellipse")
        for name in trace_names
    )
    assert any(
        annotation.get("text") == "No bound landing-dispersion samples available"
        for annotation in payload["figure"]["layout"].get("annotations", [])
    )
    assert any(
        "not available in the bound result-store record" in note
        for note in payload["notes"]
    )


def test_reentry_dispersion_plot_fails_closed_without_applicable_record(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    populated_store = ResultStore.load_json(store_path)
    store_without_dispersion = ResultStore(
        run_metadata=dict(populated_store.run_metadata),
        stack_metadata=dict(populated_store.stack_metadata),
    )
    for record in populated_store.records:
        if record.id != "safety.reentry_dispersion":
            store_without_dispersion.add(record)
    store_without_dispersion.write_json(store_path)
    _write_plot_datasets(tmp_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(
        create_app(result_store_path=store_path, mission_path=mission_path)
    )

    response = client.get("/api/v2/plots/safety/reentry-dispersion")

    assert response.status_code == 404
    assert response.json()["detail"] == (
        "no applicable safety.reentry_dispersion result for the active scenario"
    )


def test_entry_profile_plot_omits_corridor_warning_when_order_is_valid(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get(
        "/api/v2/plots/mission/entry-profile",
        params={"concept": "Hosted_IOD", "mode": "distribution"},
    )

    assert response.status_code == 200
    notes = response.json().get("notes", [])
    assert any("Corridor FPA ordering" in note for note in notes)
    assert any(
        "Interpretation note: for negative entry FPA values" in note for note in notes
    )
    assert not any("ordering failed sanity check" in note for note in notes)


def test_entry_profile_plot_flags_invalid_corridor_order_in_notes(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store = ResultStore.load_json(store_path)
    entry_corridor = store.require("mission.entry_corridor")
    entry_corridor.values["nominal_fpa_deg"] = -1.8
    entry_corridor.values["fpa_steep_deg"] = -0.6
    entry_corridor.values["fpa_shallow_deg"] = -2.4
    entry_corridor.values["corridor_order_valid"] = False
    store.write_json(store_path)

    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get(
        "/api/v2/plots/mission/entry-profile",
        params={"concept": "Hosted_IOD", "mode": "distribution"},
    )

    assert response.status_code == 200
    notes = response.json().get("notes", [])
    assert any("Corridor FPA ordering" in note for note in notes)
    assert any(
        "Interpretation note: for negative entry FPA values" in note for note in notes
    )
    assert any("ordering failed sanity check" in note for note in notes)


def test_programme_evidence_endpoint_returns_cost_and_anchor_payload(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path, trade_path = _write_mission_and_trade_inputs(tmp_path)
    client = TestClient(
        create_app(
            result_store_path=store_path,
            mission_path=mission_path,
            trade_study_path=trade_path,
        )
    )

    response = client.get("/api/v2/programme/evidence", params={"uq_mode": "sensitivity"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["uq_mode"] == "sensitivity"
    assert payload["uq_cost_factor"] > 1.0
    assert payload["uq_schedule_factor"] > 1.0
    assert payload["launch_cost_per_kg_low_gbp"] == 8000.0
    assert payload["launch_cost_per_kg_high_gbp"] == 15000.0
    assert payload["hosted_all_up_anchor_gbp"] == 1200000.0
    assert payload["trade_study_topdown_p50_gbp"] == 1736500.0
    assert payload["trade_study_best_config_cost_gbp"] == 480000.0
    assert payload["mission_programme_inputs"]["launch_cost_GBP"] == 250000.0
    assert payload["cost_reconciliation"]["selected_concept"] == "Free_Flyer_Bus"
    assert payload["cost_reconciliation"]["topdown_p50_gbp"] == 1736500.0
    assert payload["cost_reconciliation"]["direct_config_cost_gbp"] == 480000.0
    assert payload["cost_reconciliation"]["launch_double_count_risk"] is True
    assert payload["cost_reconciliation"]["launch_double_count_note"] is not None
    assert len(payload["procurement_maturity"]) >= 1
    assert len(payload["method_exposure"]) >= 1
    assert payload["method_exposure"][0]["method"]
    rows = payload["cost_driver_rows"]
    assert any(row["pbs_item"] == "Host Mission Service" for row in rows)
    assert any(row["pbs_item"] == "MAIT Aggregate" for row in rows)
    assert any(row["source"] == "mission.cost_model.milestone_costs" for row in rows)
    assert len(payload["schedule_tasks"]) >= 1
    assert payload["schedule_tasks"][0]["source"] == "mission.cost_model.milestone_costs"
    assert payload["schedule_tasks"][0]["milestone_key"] is not None

    v2_response = client.get("/api/v2/programme/evidence", params={"uq_mode": "sensitivity"})

    assert v2_response.status_code == 200
    v2_payload = v2_response.json()
    assert v2_payload["schema_version"] == "2.0"
    assert "selected_architecture" not in v2_payload
    assert v2_payload["cost_driver_rows"] == payload["cost_driver_rows"]


def test_programme_evidence_schedule_falls_back_without_milestone_costs(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    mission_path.write_text(
        json.dumps(
            {
                "programme": {
                    "schedule_months": 18.0,
                    "launch_cost_GBP": 250_000,
                },
                "cost_model": {
                    "programme_direct_costs": [
                        {
                            "type": "procurement",
                            "amount_GBP": 250_000,
                            "description": "Launch rideshare",
                            "confidence": "PRELIMINARY",
                        }
                    ]
                },
            }
        )
    )
    trade_path = tmp_path / "trade_study.json"
    trade_path.write_text(json.dumps({"cost": {"topdown": {"p50_GBP": 1_500_000}}}))
    client = TestClient(
        create_app(
            result_store_path=store_path,
            mission_path=mission_path,
            trade_study_path=trade_path,
        )
    )

    response = client.get("/api/v2/programme/evidence")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["schedule_tasks"]) >= 1
    assert payload["schedule_tasks"][0]["task_id"] == "srr_package"
    assert payload["schedule_tasks"][0]["source"] == "derived.programme_template"
    assert payload["schedule_tasks"][0]["milestone_key"] is None
    assert payload["cost_reconciliation"]["selected_concept"] == "Free_Flyer_Bus"
    assert payload["cost_reconciliation"]["launch_double_count_risk"] is True
    assert len(payload["procurement_maturity"]) >= 1
    assert len(payload["method_exposure"]) >= 1


def test_entry_tps_evidence_endpoint_returns_candidate_table(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    _write_plot_datasets(tmp_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/entry/tps-evidence", params={"uq_mode": "range"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["uq_mode"] == "range"
    assert payload["uq_thickness_factor"] > 1.0
    assert "selected_architecture" not in payload
    assert payload["selected_concept"] == "Hosted_IOD"
    assert payload["selected_material"] == "HARLEM"
    rows = {row["material"]: row for row in payload["candidates"]}
    assert "HARLEM" in rows
    assert "ZURAM" in rows
    assert "ASTERM" in rows
    assert "P50" in rows
    assert rows["HARLEM"]["recommended_thickness_mm"] is not None
    for material in ("HARLEM", "ZURAM", "ASTERM", "P50"):
        assert rows[material]["state"] == "evidence"
        assert rows[material]["density_kg_m3"] is not None
        assert rows[material]["h_abl_j_kg"] is not None
        assert rows[material]["k_w_mk"] is not None
        assert rows[material]["recommended_thickness_mm"] is not None

    v2_response = client.get("/api/v2/entry/tps-evidence", params={"uq_mode": "range"})

    assert v2_response.status_code == 200
    v2_payload = v2_response.json()
    assert v2_payload["schema_version"] == "2.0"
    assert v2_payload["selected_concept"] == "Hosted_IOD"
    assert "selected_architecture" not in v2_payload
    assert v2_payload["candidates"] == payload["candidates"]


def test_entry_tps_evidence_switches_with_requested_concept(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    mission_path.write_text(
        json.dumps(
            {
                "missions": [
                    {
                        "name": "Hosted_IOD",
                        "architecture": "hosted_cubelab_iod",
                        "diameter_m": 0.20,
                        "reentry_kit": {"forebody": {"tps_material": "P50"}},
                    },
                    {
                        "name": "Free_Flyer_Bus",
                        "architecture": "free_flyer_bus",
                        "diameter_m": 0.42,
                        "reentry_kit": {"forebody": {"tps_material": "HARLEM"}},
                    },
                ]
            }
        )
    )
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    hosted = client.get("/api/v2/entry/tps-evidence", params={"concept": "Hosted_IOD"})
    free_flyer = client.get(
        "/api/v2/entry/tps-evidence",
        params={"concept": "Free_Flyer_Bus"},
    )

    assert hosted.status_code == 200
    assert free_flyer.status_code == 200

    hosted_payload = hosted.json()
    ff_payload = free_flyer.json()
    assert hosted_payload["selected_concept"] == "Hosted_IOD"
    assert ff_payload["selected_concept"] == "Free_Flyer_Bus"
    assert hosted_payload["selected_material"] == "P50"
    assert ff_payload["selected_material"] == "HARLEM"
    assert hosted_payload["reference_diameter_m"] == 0.2
    assert ff_payload["reference_diameter_m"] == 0.42

    hosted_rows = {row["material"]: row for row in hosted_payload["candidates"]}
    ff_rows = {row["material"]: row for row in ff_payload["candidates"]}
    assert set(hosted_rows) == {"HARLEM", "ZURAM", "ASTERM", "P50"}
    assert set(ff_rows) == {"HARLEM", "ZURAM", "ASTERM", "P50"}
    for material in ("HARLEM", "ZURAM", "ASTERM", "P50"):
        assert hosted_rows[material]["state"] == "evidence"
        assert ff_rows[material]["state"] == "evidence"
        hosted_mass = hosted_rows[material]["estimated_mass_kg"]
        ff_mass = ff_rows[material]["estimated_mass_kg"]
        assert hosted_mass is not None
        assert ff_mass is not None
        assert ff_mass > hosted_mass


def test_entry_tps_evidence_suppresses_char_claims_below_l2(tmp_path: Path) -> None:
    store = ResultStore(
        run_metadata={
            "selected_architecture": "hosted_cubelab_iod",
            "selected_concept": "Hosted_IOD",
        },
        stack_metadata={"name": "default"},
    )
    store.add(
        AnalysisResultRecord(
            id="mission.entry_tps",
            module_id="mission.entry_tps.low",
            status=AnalysisStatus.warning,
            values={
                "fidelity_method": "conduction_constant_property",
                "fidelity_rung": "L1",
                "physics_claims": [
                    "In-depth material response with decomposition/char state tracking.",
                    "Radiative-equilibrium surface treatment with reradiation term (Eq. 8b form).",
                ],
                "char_depth_m": 0.0012,
                "candidate_rows": [
                    {
                        "material": "HARLEM",
                        "recommended_thickness_mm": 4.0,
                        "char_depth_mm": 1.2,
                    }
                ],
            },
        )
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/entry/tps-evidence")

    assert response.status_code == 200
    payload = response.json()
    assert payload["fidelity_rung"] == "L1"
    assert payload["char_depth_m"] is None
    assert payload["candidates"][0]["char_depth_mm"] is None
    assert all(
        "in-depth material response" not in str(claim).lower()
        and "decomposition" not in str(claim).lower()
        for claim in payload["physics_claims"]
    )


def test_entry_tps_evidence_exposes_l3_external_adapter_contract(tmp_path: Path) -> None:
    store = ResultStore(
        run_metadata={
            "selected_architecture": "hosted_cubelab_iod",
            "selected_concept": "Hosted_IOD",
        },
        stack_metadata={"name": "default"},
    )
    store.add(
        AnalysisResultRecord(
            id="mission.entry_tps",
            module_id="mission.entry_tps.low",
            status=AnalysisStatus.blocked,
            values={
                "fidelity_method": "cma_charring",
                "fidelity_rung": "L3",
                "fidelity_label": "CMA-class charring ablator (external adapter required)",
                "physics_claims": [
                    "Reserved for high-fidelity external CMA-class charring-ablation response.",
                ],
                "external_adapter_name": "cma_charring",
                "external_adapter_status": "not_configured",
                "external_required_outputs": [
                    "recession_depth_m",
                    "char_depth_m",
                    "peak_bondline_temperature_k",
                ],
                "candidate_rows": [],
            },
            warnings=["external adapter is not configured"],
        )
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/entry/tps-evidence")

    assert response.status_code == 200
    payload = response.json()
    assert payload["fidelity_method"] == "cma_charring"
    assert payload["fidelity_rung"] == "L3"
    assert payload["external_adapter_status"] == "not_configured"
    assert payload["external_adapter_name"] == "cma_charring"
    assert "char_depth_m" in payload["external_required_outputs"]


def test_entry_tps_evidence_publishes_enriched_transient_and_depth_metrics(tmp_path: Path) -> None:
    store = ResultStore(
        run_metadata={
            "selected_architecture": "hosted_cubelab_iod",
            "selected_concept": "Hosted_IOD",
        },
        stack_metadata={"name": "default"},
    )
    store.add(
        AnalysisResultRecord(
            id="mission.entry_tps",
            module_id="mission.entry_tps.low",
            status=AnalysisStatus.warning,
            values={
                "fidelity_method": "dec_braun_decomposing",
                "fidelity_rung": "L2",
                "fidelity_label": "Dec/Braun decomposing",
                "selected_material": "HARLEM",
                "selected_trajectory_driver": "hf_sizing",
                "payload_temperature_limit_k": 310.0,
                "payload_temperature_limit_pass": False,
                "surface_balance_converged": True,
                "max_surface_balance_residual_k": 0.31,
                "max_surface_balance_iterations": 6,
                "thermal_depth_basis": "Sensor depths reference surviving insulation thickness.",
                "wall_temperature_time_s": [0.0, 5.0, 10.0],
                "wall_temperature_surface_k": [300.0, 500.0, 450.0],
                "wall_temperature_backface_k": [295.0, 320.0, 340.0],
                "in_depth_sensor_depths_m": [0.0, 0.001, 0.002],
                "in_depth_temperature_profiles_k": [
                    [300.0, 450.0, 420.0],
                    [292.0, 352.0, 361.0],
                    [286.0, 323.0, 342.0],
                ],
                "in_depth_char_fraction_profiles": [
                    [0.1, 0.35, 0.9],
                    [0.05, 0.2, 0.4],
                    [0.0, 0.05, 0.1],
                ],
                "in_depth_char_final_profile": [0.9, 0.4, 0.1],
                "candidate_rows": [
                    {
                        "material": "HARLEM",
                        "recommended_thickness_mm": 4.2,
                        "estimated_mass_kg": 0.18,
                        "state": "evidence",
                    }
                ],
            },
        )
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/entry/tps-evidence")

    assert response.status_code == 200
    payload = response.json()
    assert payload["wall_temperature_sample_count"] == 3
    assert payload["wall_temperature_time_span_s"] == 10.0
    assert payload["peak_surface_temperature_time_s"] == 5.0
    assert payload["peak_backface_temperature_time_s"] == 10.0
    assert payload["surface_temperature_rise_k"] == 200.0
    assert payload["backface_temperature_rise_k"] == 45.0
    assert payload["selected_trajectory_driver"] == "hf_sizing"
    assert payload["payload_temperature_limit_k"] == 310.0
    assert payload["payload_temperature_limit_pass"] is False
    assert payload["surface_balance_converged"] is True
    assert payload["max_surface_balance_iterations"] == 6
    assert payload["in_depth_sensor_count"] == 3
    assert payload["in_depth_profile_sample_count"] == 3
    assert payload["in_depth_max_depth_m"] == 0.002
    assert payload["in_depth_peak_temperature_k"] == 450.0
    assert payload["in_depth_peak_temperature_time_s"] == 5.0
    assert payload["in_depth_peak_temperature_depth_m"] == 0.0
    assert payload["in_depth_char_profile_available"] is True
    assert payload["in_depth_char_peak_fraction"] == 0.9
    assert payload["in_depth_char_peak_depth_m"] == 0.0


def test_system_physical_evidence_endpoint_returns_pbs_thermal_and_ops(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    trade_path = tmp_path / "trade_study.json"
    trade_path.write_text(
        json.dumps(
            {
                "comms_trade": {
                    "Hosted_IOD": {
                        "science_data_rate_kbps": 0.5,
                        "worst_case_downlink_margin_dB": 14.2,
                    }
                }
            }
        )
    )
    client = TestClient(
        create_app(
            result_store_path=store_path,
            mission_path=mission_path,
            trade_study_path=trade_path,
        )
    )

    response = client.get("/api/v2/system/physical-evidence", params={"uq_mode": "range"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["uq_mode"] == "range"
    assert payload["uq_margin_factor"] > 1.0
    assert "selected_architecture" not in payload
    assert payload["selected_concept"] == "Hosted_IOD"
    assert payload["thermal_fidelity_method"] in {"asserted_profile", "analytic_orbital_flux"}
    assert isinstance(payload["thermal_fidelity_rung"], str)
    assert isinstance(payload["available_thermal_fidelities"], list)
    assert len(payload["thermal_physics_claims"]) > 0
    assert len(payload["thermal_limitations"]) > 0
    assert len(payload["pbs_rows"]) >= 5
    assert any(row["item_name"] == "Payload Assembly" for row in payload["pbs_rows"])
    assert payload["payload_thermal_control"] is not None
    assert payload["thermal_closure"] is not None
    assert payload["thermal_closure"]["provider_kind"] == "host_regulated"
    assert payload["thermal_closure"]["hot_margin_k"] == pytest.approx(-0.8)
    assert payload["thermal_closure"]["cold_margin_k"] == pytest.approx(0.2)
    assert payload["thermal_closure"]["summary_margin_k"] == pytest.approx(-0.8)
    assert payload["thermal_closure"]["sensitivity_kind"] == "conductance"
    assert len(payload["thermal_closure"]["conductance_sensitivity"]) == 3
    assert payload["thermal_closure"]["conductance_sensitivity"][0][
        "hot_margin_k"
    ] == pytest.approx(-1.6)
    assert len(payload["thermal_closure"]["interface_demand"]) >= 3
    assert payload["science_return_result"] is not None
    assert len(payload["thermal_modes"]) > 0
    assert len(payload["power_modes"]) > 0
    assert isinstance(payload["kit_verdict"], dict)
    assert "comms_payload_ops_result" not in payload
    assert "comms_payload_ops" not in payload
    assert len(payload["trace_rows"]) >= 3
    assert payload["trace_rows"][0]["key"] == "payload-thermal"

    v2_response = client.get("/api/v2/system/physical-evidence", params={"uq_mode": "range"})

    assert v2_response.status_code == 200
    v2_payload = v2_response.json()
    assert v2_payload["schema_version"] == "2.0"
    assert v2_payload["selected_concept"] == "Hosted_IOD"
    assert "selected_architecture" not in v2_payload
    assert v2_payload["trace_rows"] == payload["trace_rows"]


def test_system_physical_evidence_ignores_legacy_comms_payload_ops_when_result_absent(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    store_payload["results"] = [
        row for row in store_payload.get("results", [])
        if row.get("id") != "system.comms_payload_ops"
    ]
    store_path.write_text(json.dumps(store_payload, indent=2, sort_keys=True))

    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    trade_path = tmp_path / "trade_study.json"
    trade_path.write_text(
        json.dumps(
            {
                "comms_trade": {
                    "Hosted_IOD": {
                        "science_data_rate_kbps": 0.5,
                        "worst_case_downlink_margin_dB": 14.2,
                    }
                }
            }
        )
    )
    client = TestClient(
        create_app(
            result_store_path=store_path,
            mission_path=mission_path,
            trade_study_path=trade_path,
        )
    )

    response = client.get("/api/v2/system/physical-evidence", params={"uq_mode": "nominal"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["science_return_result"] is not None
    assert "comms_payload_ops_result" not in payload
    assert "comms_payload_ops" not in payload


def test_system_physical_evidence_uses_radiator_sensitivity_for_free_surface_provider(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    run_metadata = store_payload.get("run_metadata")
    if isinstance(run_metadata, dict):
        run_metadata["selected_architecture"] = "free_flyer_bus"
        run_metadata["selected_concept"] = "Free_Flyer_Bus"
    for record in store_payload.get("results", []):
        if record.get("id") != "system.payload_thermal_control":
            continue
        values = record.setdefault("values", {})
        values["provider_kinds"] = ["free_surface_flux"]
        values["host_authority_state"] = "modeled"
        values["free_surface_flux_sensitivity"] = {
            "hot_case_id": "H1",
            "cold_case_id": "C1",
            "optics_source": "data/catalogue/thermal/host_optics.yaml",
            "nominal_radiator_area_m2": 0.08,
            "rows": [
                {
                    "attitude": "nadir",
                    "radiator_area_m2": 0.08,
                    "host_mean_K": 255.0,
                    "hot_margin_K": -0.3,
                    "cold_margin_K": -62.0,
                }
            ],
        }
        break
    store_path.write_text(json.dumps(store_payload, indent=2, sort_keys=True))

    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/system/physical-evidence", params={"uq_mode": "nominal"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["thermal_closure"] is not None
    assert payload["thermal_closure"]["provider_kind"] == "free_surface_flux"
    assert payload["thermal_closure"]["sensitivity_kind"] == "radiator"
    assert payload["thermal_closure"]["radiator_sensitivity"] is not None


def test_system_physical_evidence_lazy_conductance_sensitivity_uses_cache(
    monkeypatch,
    tmp_path: Path,
) -> None:
    from process.platform.api import _system as api_system_module

    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    for record in store_payload.get("results", []):
        if record.get("id") != "system.payload_thermal_control":
            continue
        values = record.setdefault("values", {})
        values.pop("conductance_sensitivity", None)
        values["conductance_sweep_inputs"] = {"seed": "lazy-conductance"}
        break
    store_path.write_text(json.dumps(store_payload, indent=2, sort_keys=True))
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)

    calls = {"count": 0}

    def _stub_conductance_payload(*, selected_architecture: str, sweep_inputs: dict[str, object]) -> dict[str, object]:
        calls["count"] += 1
        assert selected_architecture == "hosted_cubelab_iod"
        assert sweep_inputs == {"seed": "lazy-conductance"}
        return {
            "rows": [
                {"variant": "low", "hot_margin_K": -1.0, "cold_margin_K": 0.5, "binds": "hot"},
                {"variant": "nominal", "hot_margin_K": -0.5, "cold_margin_K": 0.2, "binds": "hot"},
                {"variant": "high", "hot_margin_K": 0.1, "cold_margin_K": -0.4, "binds": "cold"},
            ]
        }

    # Patch where the name is looked up, not where it used to live: Arc B1 moved
    # this helper and its caller into api/_system.py, so patching app's namespace
    # would silently have no effect.
    monkeypatch.setattr(
        api_system_module,
        "_build_conductance_sensitivity_payload_from_inputs",
        _stub_conductance_payload,
    )

    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))
    first = client.get("/api/v2/system/physical-evidence", params={"uq_mode": "nominal"})
    second = client.get("/api/v2/system/physical-evidence", params={"uq_mode": "nominal"})

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(first.json()["thermal_closure"]["conductance_sensitivity"]) == 3
    assert len(second.json()["thermal_closure"]["conductance_sensitivity"]) == 3
    assert calls["count"] == 1


def test_payload_survival_evidence_lazy_radiator_sensitivity_uses_cache(
    monkeypatch,
    tmp_path: Path,
) -> None:
    from process.platform.api import _thermal_interface as api_thermal_module

    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    run_metadata = store_payload.get("run_metadata")
    if isinstance(run_metadata, dict):
        run_metadata["selected_architecture"] = "free_flyer_bus"
        run_metadata["selected_concept"] = "Free_Flyer_Bus"
    for record in store_payload.get("results", []):
        if record.get("id") != "system.payload_thermal_control":
            continue
        values = record.setdefault("values", {})
        values["provider_kinds"] = ["free_surface_flux"]
        values.pop("free_surface_flux_sensitivity", None)
        values["radiator_sweep_inputs"] = {"seed": "lazy-radiator"}
        break
    store_path.write_text(json.dumps(store_payload, indent=2, sort_keys=True))
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)

    calls = {"count": 0}

    def _stub_radiator_payload(*, selected_architecture: str, sweep_inputs: dict[str, object]) -> dict[str, object]:
        calls["count"] += 1
        assert selected_architecture == "free_flyer_bus"
        assert sweep_inputs == {"seed": "lazy-radiator"}
        return {
            "hot_case_id": "H1",
            "cold_case_id": "C1",
            "optics_source": "data/catalogue/thermal/host_optics.yaml",
            "nominal_radiator_area_m2": 0.08,
            "rows": [
                {
                    "attitude": "nadir",
                    "radiator_area_m2": 0.08,
                    "host_mean_K": 255.0,
                    "hot_margin_K": -0.3,
                    "cold_margin_K": -62.0,
                }
            ],
        }

    # As above: this helper and its caller now live in api/_thermal_interface.py.
    monkeypatch.setattr(
        api_thermal_module,
        "_build_radiator_sensitivity_payload_from_inputs",
        _stub_radiator_payload,
    )

    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))
    first = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "nominal"})
    second = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "nominal"})

    assert first.status_code == 200
    assert second.status_code == 200
    first_sensitivity = first.json()["free_surface_flux_sensitivity"]
    second_sensitivity = second.json()["free_surface_flux_sensitivity"]
    assert isinstance(first_sensitivity, dict)
    assert isinstance(second_sensitivity, dict)
    assert len(first_sensitivity["rows"]) == 1
    assert len(second_sensitivity["rows"]) == 1
    assert calls["count"] == 1


def test_payload_survival_evidence_endpoint_returns_phase2_contract(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store = ResultStore.load_json(store_path)
    store.run_metadata["selected_scenario"] = {
        "slug": "hosted_reentry",
        "configuration": "data_only",
    }
    store.write_json(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "range"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["uq_mode"] == "range"
    assert "selected_architecture" not in payload
    assert payload["selected_concept"] == "Hosted_IOD"
    assert payload["envelope_display_name"] == "Mission spec"
    assert payload["envelope_provenance"] == "mission_declared"
    assert payload["thermal_fidelity_method"] in {"asserted_profile", "analytic_orbital_flux"}
    assert isinstance(payload["thermal_fidelity_rung"], str)
    assert isinstance(payload["available_thermal_fidelities"], list)
    assert len(payload["thermal_physics_claims"]) > 0
    assert len(payload["thermal_limitations"]) > 0
    assert payload["verdict"]["bus"] == "OPEN"
    assert payload["verdict"]["science"] == "OPEN"
    assert payload["verdict"]["payload"] == "INFEASIBLE"
    assert payload["payload_subverdicts"]["science_quality"] == "INFEASIBLE"
    assert payload["payload_subverdicts"]["survival"] == "INFEASIBLE"
    assert payload["survival_energy_required_wh"] == pytest.approx(160.0)
    assert payload["survival_energy_available_wh"] == pytest.approx(120.0)
    assert payload["survival_energy_pass"] is False
    assert isinstance(payload["power_modes"], list)
    assert len(payload["power_modes"]) > 0
    assert isinstance(payload["kit_verdict"], dict)
    assert payload["band_status"] == "warning"
    assert payload["gradient_k"] == pytest.approx(0.7)
    assert payload["gradient_tolerance_k"] == pytest.approx(1.5)
    assert payload["hot_worst_case_id"] == "H1"
    assert payload["cold_worst_case_id"] == "C1"
    assert len(payload["ladder"]) == 3
    assert isinstance(payload["excursion"], list)
    assert isinstance(payload["cases"], list)
    assert isinstance(payload["heater"], dict)
    assert isinstance(payload["sun_pointing_whatif"], dict)
    tiers_by_name = {row["tier"]: row for row in payload["ladder"]}
    assert tiers_by_name["science"]["is_sourced"] is True
    assert tiers_by_name["survival"]["is_sourced"] is True
    assert tiers_by_name["storage"]["is_sourced"] is True
    assert isinstance(tiers_by_name["science"]["applied_case_ids"], list)
    assert isinstance(tiers_by_name["survival"]["applied_case_ids"], list)
    assert isinstance(tiers_by_name["storage"]["applied_case_ids"], list)
    if payload["cases"]:
        assert "source" in payload["cases"][0]
        assert "assumption_class" in payload["cases"][0]
    assert any("Hot-side thermal margin is negative" in action for action in payload["open_actions"])

    v2_response = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "range"})

    assert v2_response.status_code == 200
    v2_payload = v2_response.json()
    assert v2_payload["schema_version"] == "2.0"
    assert v2_payload["selected_concept"] == "Hosted_IOD"
    assert v2_payload["selected_scenario"] == {
        "slug": "hosted_reentry",
        "configuration": "data_only",
    }
    assert "selected_architecture" not in v2_payload
    assert v2_payload["cases"] == payload["cases"]


def test_payload_science_return_endpoint_flags_host_cadence_unsourced(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store = ResultStore.load_json(store_path)
    store.run_metadata["selected_scenario"] = {
        "slug": "hosted_reentry",
        "configuration": "data_only",
    }
    store.write_json(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/payload/science-return", params={"uq_mode": "nominal"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["verdict"] == "OPEN"
    assert payload["mvp_returns"] is None
    assert payload["contact_windows_per_day"] is None
    assert len(payload["generation_sources"]) == 4
    assert sum(row["rate_mb"] for row in payload["generation_sources"]) == pytest.approx(
        payload["gen_per_orbit_mb"]
    )
    assert payload["tiers"]["l0_state"] == "na"
    assert payload["tiers"]["l1_state"] == "na"
    assert payload["tiers"]["l2_state"] == "na"
    assert payload["tiers"]["l3_state"] == "na"
    assert any("Host cadence unsourced" in action for action in payload["open_actions"])

    v2_response = client.get("/api/v2/payload/science-return", params={"uq_mode": "nominal"})

    assert v2_response.status_code == 200
    v2_payload = v2_response.json()
    assert v2_payload["schema_version"] == "2.0"
    assert v2_payload["selected_concept"] == "Hosted_IOD"
    assert v2_payload["selected_scenario"] == {
        "slug": "hosted_reentry",
        "configuration": "data_only",
    }
    assert "selected_architecture" not in v2_payload
    assert v2_payload["generation_sources"] == payload["generation_sources"]


def test_payload_survival_science_verdict_uses_science_return_record(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    for record in store_payload.get("results", []):
        if record.get("id") != "system.science_return":
            continue
        values = record.setdefault("values", {})
        values["science_verdict"] = "CLOSED"
        values["critical_blocker"] = "No active science-return blocker."
        values["mvp_returns"] = True
        values["contact_windows_per_day"] = 4.5
        values["downlink_per_orbit_mb"] = 1.2
        values["net_per_orbit_mb"] = -0.4
        values["tiers"] = {"l0": 100.0, "l1": 100.0, "l2": 100.0, "l3": 65.0}
        break
    store_path.write_text(json.dumps(store_payload, indent=2, sort_keys=True))

    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "nominal"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["verdict"]["science"] == "CLOSED"


def test_payload_survival_evidence_uses_selected_requirement_envelope_for_ladder_and_limits(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    run_metadata = store_payload.get("run_metadata")
    if isinstance(run_metadata, dict):
        run_metadata["selected_requirement_envelope"] = "strict_37±1"
    for record in store_payload.get("results", []):
        if record.get("id") != "system.payload_thermal_control":
            continue
        values = record.setdefault("values", {})
        values["envelope_name"] = "strict_37±1"
        values["envelope_provenance"] = "catalogue_preset"
        values["science_hot_limit_K"] = 311.15
        values["science_cold_limit_K"] = 309.15
        values["science_margin_hot_K"] = 0.5
        values["science_margin_cold_K"] = 0.4
        break
    store_path.write_text(json.dumps(store_payload, indent=2, sort_keys=True))

    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "nominal"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["envelope_display_name"] == "strict_37±1"
    assert payload["envelope_provenance"] == "catalogue_preset"
    science = next((row for row in payload["ladder"] if row["tier"] == "science"), None)
    assert isinstance(science, dict)
    assert science["min_c"] == pytest.approx(36.0, abs=1e-3)
    assert science["max_c"] == pytest.approx(38.0, abs=1e-3)
    assert payload["cold_limit_c"] == pytest.approx(36.0, abs=1e-3)
    assert payload["hot_limit_c"] == pytest.approx(38.0, abs=1e-3)
    assert payload["hot_margin_k"] == pytest.approx(0.5)
    assert payload["cold_margin_k"] == pytest.approx(0.4)


def test_payload_survival_evidence_rejects_read_time_requirement_envelope_override(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get(
        "/api/v2/payload/survival-evidence",
        params={
            "uq_mode": "nominal",
            "requirement_envelope": "relaxed_survival_72h",
        },
    )

    assert response.status_code == 400
    detail = response.json().get("detail")
    assert isinstance(detail, str)
    assert "scenario/select" in detail


def test_payload_survival_evidence_rejects_read_time_thermal_fidelity_override(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get(
        "/api/v2/payload/survival-evidence",
        params={
            "uq_mode": "nominal",
            "thermal_fidelity": "analytic_orbital_flux",
        },
    )

    assert response.status_code == 400
    detail = response.json().get("detail")
    assert isinstance(detail, str)
    assert "scenario/select" in detail


def test_payload_survival_evidence_endpoint_flags_unpowered_cold_worst_case(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    for record in store_payload.get("results", []):
        if record.get("id") != "system.payload_thermal_control":
            continue
        values = record.setdefault("values", {})
        values["science_margin_hot_K"] = 0.1
        values["science_margin_cold_K"] = 0.1
        values["survival_hold_margin_s"] = None
        values["survival_compliance_pass"] = None
        values["worst_case_id"] = "C2"
        values["worst_case_hot_id"] = "H1"
        values["worst_case_cold_id"] = "C2"
        values["thermal_cases"] = [
            {
                "case_id": "C2",
                "name": "Steady cold survival",
                "powered": False,
                "tier_applied": "survival",
                "sample_min_K": 263.15,
                "sample_max_K": 310.15,
                "final_mean_K": 265.15,
                "heater_duty_fraction": 0.0,
                "tier_min_K": 304.15,
                "tier_max_K": 316.15,
                "hot_margin_K": 6.0,
                "cold_margin_K": -41.0,
                "margin_K": -41.0,
                "binds": "cold",
                "time_to_limit_s": None,
                "simulated_duration_s": 8.0 * 3600.0,
                "crossing_side": "cold",
                "crossing_temp_K": 304.15,
                "transient_t_h": [0.0, 2.0, 4.0, 8.0],
                "transient_sample_c": [37.0, 24.0, 8.0, -8.0],
            }
        ]
        break
    for record in store_payload.get("results", []):
        if record.get("id") != "system.power_budget":
            continue
        values = record.setdefault("values", {})
        values["survival_energy_required_Wh"] = None
        values["survival_energy_available_Wh"] = None
        values["survival_energy_margin_Wh"] = None
        values["survival_energy_pass"] = None
        break
    store_path.write_text(json.dumps(store_payload, indent=2, sort_keys=True))

    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "nominal"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["payload_subverdicts"]["survival"] == "OPEN"
    assert payload["cases"][0]["case_id"] == "C2"
    assert payload["cases"][0]["no_crossing_within_simulated"] is True
    assert any("Unpowered survival evidence remains open" in action for action in payload["open_actions"])
    assert any("survival cannot be affirmed without longer runs" in action for action in payload["open_actions"])


def test_payload_survival_evidence_endpoint_prioritizes_hot_blocker_over_unpowered_cold_context(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    for record in store_payload.get("results", []):
        if record.get("id") != "system.payload_thermal_control":
            continue
        values = record.setdefault("values", {})
        values["science_margin_hot_K"] = -28.4
        values["science_margin_cold_K"] = 1.2
        values["science_margin_K"] = -28.4
        values["science_quality_pass"] = False
        values["survival_hold_margin_s"] = -3600.0
        values["survival_compliance_pass"] = False
        values["worst_case_id"] = "C2"
        values["science_worst_case_hot_id"] = "H1"
        values["science_worst_case_cold_id"] = "C1"
        values["thermal_cases"] = [
            {
                "case_id": "H1",
                "name": "Steady hot operational",
                "powered": True,
                "tier_applied": "science_quality",
                "sample_min_K": 310.0,
                "sample_max_K": 340.0,
                "final_mean_K": 333.0,
                "heater_duty_fraction": 0.0,
                "tier_min_K": 308.15,
                "tier_max_K": 312.15,
                "hot_margin_K": -27.85,
                "cold_margin_K": 1.85,
                "margin_K": -27.85,
                "binds": "hot",
                "time_to_limit_s": 300.0,
                "simulated_duration_s": 8.0 * 3600.0,
                "crossing_side": "hot",
                "crossing_temp_K": 312.15,
                "transient_t_h": [0.0, 1.0, 2.0],
                "transient_sample_c": [37.0, 53.0, 60.0],
            },
            {
                "case_id": "C2",
                "name": "Steady cold survival",
                "powered": False,
                "tier_applied": "survival",
                "sample_min_K": 263.15,
                "sample_max_K": 310.15,
                "final_mean_K": 265.15,
                "heater_duty_fraction": 0.0,
                "tier_min_K": 304.15,
                "tier_max_K": 316.15,
                "hot_margin_K": 6.0,
                "cold_margin_K": -41.0,
                "margin_K": -41.0,
                "binds": "cold",
                "time_to_limit_s": 14400.0,
                "simulated_duration_s": 8.0 * 3600.0,
                "crossing_side": "cold",
                "crossing_temp_K": 304.15,
                "transient_t_h": [0.0, 2.0, 4.0, 8.0],
                "transient_sample_c": [37.0, 24.0, 8.0, -8.0],
            },
        ]
        break
    store_path.write_text(json.dumps(store_payload, indent=2, sort_keys=True))

    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "nominal"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["hot_worst_case_id"] == "H1"
    assert payload["payload_subverdicts"]["science_quality"] == "INFEASIBLE"
    assert payload["payload_subverdicts"]["survival"] == "INFEASIBLE"
    assert payload["verdict"]["critical_blocker"].startswith(
        "Hot-side thermal margin is negative"
    )
    assert any("Safe-mode survival energy is short" in action for action in payload["open_actions"])


def test_payload_survival_evidence_requires_thermal_hold_even_when_energy_closes(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    for record in store_payload.get("results", []):
        if record.get("id") != "system.payload_thermal_control":
            continue
        values = record.setdefault("values", {})
        values["science_margin_hot_K"] = 0.2
        values["science_margin_cold_K"] = 0.3
        values["science_margin_K"] = 0.2
        values["science_quality_pass"] = True
        values["survival_hold_margin_s"] = -71.8 * 3600.0
        values["survival_compliance_pass"] = False
        values["science_worst_case_hot_id"] = "H1"
        values["science_worst_case_cold_id"] = "C1"
        values["survival_worst_case_id"] = "C2"
        values["thermal_cases"] = [
            {
                "case_id": "H1",
                "name": "Steady hot operational",
                "powered": True,
                "tier_applied": "science_quality",
                "sample_min_K": 309.15,
                "sample_max_K": 311.95,
                "final_mean_K": 310.15,
                "heater_duty_fraction": 0.0,
                "tier_min_K": 308.15,
                "tier_max_K": 312.15,
                "hot_margin_K": 0.2,
                "cold_margin_K": 1.0,
                "margin_K": 0.2,
                "binds": "hot",
                "time_to_limit_s": None,
                "simulated_duration_s": 8.0 * 3600.0,
                "crossing_side": None,
                "crossing_temp_K": None,
                "transient_t_h": [0.0, 2.0, 4.0, 8.0],
                "transient_sample_c": [37.0, 37.1, 37.2, 37.3],
            },
            {
                "case_id": "C2",
                "name": "Steady cold survival",
                "powered": False,
                "tier_applied": "survival",
                "sample_min_K": 263.15,
                "sample_max_K": 310.15,
                "final_mean_K": 265.15,
                "heater_duty_fraction": 0.0,
                "tier_min_K": 304.15,
                "tier_max_K": 316.15,
                "hot_margin_K": 6.0,
                "cold_margin_K": -41.0,
                "margin_K": -41.0,
                "binds": "cold",
                "time_to_limit_s": 0.2 * 3600.0,
                "simulated_duration_s": 8.0 * 3600.0,
                "crossing_side": "cold",
                "crossing_temp_K": 304.15,
                "transient_t_h": [0.0, 0.1, 0.2, 1.0],
                "transient_sample_c": [37.0, 33.0, 31.0, 20.0],
            },
        ]
        break
    for record in store_payload.get("results", []):
        if record.get("id") != "system.power_budget":
            continue
        values = record.setdefault("values", {})
        values["survival_energy_required_Wh"] = 500.0
        values["survival_energy_available_Wh"] = 1200.0
        values["survival_energy_margin_Wh"] = 700.0
        values["survival_energy_pass"] = True
        break
    store_path.write_text(json.dumps(store_payload, indent=2, sort_keys=True))

    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "nominal"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["survival_energy_pass"] is True
    assert payload["payload_subverdicts"]["science_quality"] == "CLOSED"
    assert payload["payload_subverdicts"]["survival"] == "INFEASIBLE"
    assert payload["verdict"]["payload"] == "INFEASIBLE"
    assert payload["verdict"]["critical_blocker"].startswith(
        "Unpowered survival first limit crossing"
    )
    assert any("Safe-mode survival energy closes" in action for action in payload["open_actions"])
    assert any(
        "survival remains open/infeasible until thermal hold evidence closes" in action
        for action in payload["open_actions"]
    )


def test_payload_survival_evidence_can_close_with_powered_safe_mode_thermal_and_energy(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    for record in store_payload.get("results", []):
        if record.get("id") != "system.payload_thermal_control":
            continue
        values = record.setdefault("values", {})
        values["science_margin_hot_K"] = 0.4
        values["science_margin_cold_K"] = 0.3
        values["science_margin_K"] = 0.3
        values["science_quality_pass"] = True
        values["science_worst_case_hot_id"] = "H1"
        values["science_worst_case_cold_id"] = "C1"
        values["required_survival_hold_s"] = 72.0 * 3600.0
        values["survival_thermal_basis"] = "powered_safe_mode"
        values["survival_case_source"] = "power_modes.safe thermal_case_link (X2)"
        values["survival_worst_case_id"] = "X2_SAFE_HOLD"
        values["survival_hold_margin_s"] = 0.5 * 3600.0
        values["survival_compliance_pass"] = True
        values["active_control_lost_worst_case_id"] = "C2"
        values["active_control_lost_hold_margin_s"] = -71.8 * 3600.0
        values["active_control_lost_compliance_pass"] = False
        values["thermal_cases"] = [
            {
                "case_id": "H1",
                "name": "Steady hot operational",
                "powered": True,
                "tier_applied": "science_quality",
                "sample_min_K": 309.15,
                "sample_max_K": 311.75,
                "final_mean_K": 310.55,
                "heater_duty_fraction": 0.0,
                "tier_min_K": 308.15,
                "tier_max_K": 312.15,
                "hot_margin_K": 0.4,
                "cold_margin_K": 1.0,
                "margin_K": 0.4,
                "binds": None,
                "time_to_limit_s": None,
                "simulated_duration_s": 8.0 * 3600.0,
                "crossing_side": None,
                "crossing_temp_K": None,
                "transient_t_h": [0.0, 2.0, 4.0, 8.0],
                "transient_sample_c": [37.0, 37.0, 37.1, 37.2],
            },
            {
                "case_id": "X2_SAFE_HOLD",
                "name": "Cold-biased cyclic orbit (powered safe-mode hold)",
                "powered": True,
                "tier_applied": "survival",
                "sample_min_K": 305.15,
                "sample_max_K": 311.15,
                "final_mean_K": 308.35,
                "heater_duty_fraction": 0.82,
                "tier_min_K": 304.15,
                "tier_max_K": 316.15,
                "hot_margin_K": 5.0,
                "cold_margin_K": 1.0,
                "margin_K": 1.0,
                "binds": None,
                "time_to_limit_s": None,
                "simulated_duration_s": 72.0 * 3600.0,
                "crossing_side": None,
                "crossing_temp_K": None,
                "transient_t_h": [0.0, 24.0, 48.0, 72.0],
                "transient_sample_c": [37.0, 36.8, 36.6, 36.5],
            },
            {
                "case_id": "C2",
                "name": "Steady cold survival (unpowered branch)",
                "powered": False,
                "tier_applied": "survival",
                "sample_min_K": 263.15,
                "sample_max_K": 309.15,
                "final_mean_K": 265.15,
                "heater_duty_fraction": 0.0,
                "tier_min_K": 304.15,
                "tier_max_K": 316.15,
                "hot_margin_K": 7.0,
                "cold_margin_K": -41.0,
                "margin_K": -41.0,
                "binds": "cold",
                "time_to_limit_s": 0.2 * 3600.0,
                "simulated_duration_s": 8.0 * 3600.0,
                "crossing_side": "cold",
                "crossing_temp_K": 304.15,
                "transient_t_h": [0.0, 0.1, 0.2, 1.0],
                "transient_sample_c": [37.0, 33.0, 31.0, 20.0],
            },
        ]
        break
    for record in store_payload.get("results", []):
        if record.get("id") != "system.power_budget":
            continue
        values = record.setdefault("values", {})
        values["survival_energy_required_Wh"] = 500.0
        values["survival_energy_available_Wh"] = 1200.0
        values["survival_energy_margin_Wh"] = 700.0
        values["survival_energy_pass"] = True
        break
    store_path.write_text(json.dumps(store_payload, indent=2, sort_keys=True))

    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/payload/survival-evidence", params={"uq_mode": "nominal"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["survival_energy_pass"] is True
    assert payload["payload_subverdicts"]["science_quality"] == "CLOSED"
    assert payload["payload_subverdicts"]["survival"] == "CLOSED"
    assert payload["verdict"]["payload"] == "CLOSED"
    assert any("Safe-mode survival energy closes" in action for action in payload["open_actions"])
    assert any(
        "Survival closure uses powered safe-mode thermal hold plus energy" in action
        for action in payload["open_actions"]
    )
    assert any(
        "Active-control-lost (heater-off) first limit crossing is below required hold" in action
        for action in payload["open_actions"]
    )


def test_payload_thermal_case_endpoint_returns_transient_for_selected_case(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    for record in store_payload.get("results", []):
        if record.get("id") != "system.payload_thermal_control":
            continue
        values = record.setdefault("values", {})
        values["thermal_cases"] = [
            {
                "case_id": "C2",
                "name": "Steady cold survival",
                "powered": False,
                "tier_applied": "survival",
                "sample_min_K": 263.15,
                "sample_max_K": 310.15,
                "final_mean_K": 265.15,
                "heater_duty_fraction": 0.0,
                "tier_min_K": 304.15,
                "tier_max_K": 316.15,
                "hot_margin_K": 6.0,
                "cold_margin_K": -41.0,
                "margin_K": -41.0,
                "binds": "cold",
                "time_to_limit_s": 14400.0,
                "simulated_duration_s": 8.0 * 3600.0,
                "crossing_side": "cold",
                "crossing_temp_K": 304.15,
                "transient_t_h": [0.0, 2.0, 4.0, 8.0],
                "transient_sample_c": [37.0, 24.0, 8.0, -8.0],
            }
        ]
        break
    store_path.write_text(json.dumps(store_payload, indent=2, sort_keys=True))

    mission_path = tmp_path / "MISSION.yaml"
    _write_payload_survival_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/payload/thermal-case/C2", params={"uq_mode": "nominal"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["case_id"] == "C2"
    assert payload["tier_applied"] == "survival"
    assert payload["crossing_side"] == "cold"
    assert payload["crossing_temp_c"] == pytest.approx(31.0, abs=1e-3)
    assert payload["t_h"] == [0.0, 2.0, 4.0, 8.0]
    assert payload["sample_c"] == [37.0, 24.0, 8.0, -8.0]
    assert client.get("/api/v2/payload/thermal-case/C2", params={"uq_mode": "nominal"}).json() == payload


def test_architecture_compatibility_endpoint_returns_payload_to_platform_map(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/architecture/compatibility", params={"uq_mode": "range"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["uq_mode"] == "range"
    assert "selected_architecture" not in payload
    assert payload["selected_concept"] == "Hosted_IOD"
    assert isinstance(payload["analysis_stack"], dict)
    assert isinstance(payload["compatibility_rows"], list)
    rows_by_area = {row["area"]: row for row in payload["compatibility_rows"]}
    assert payload["decision"] == "incompatible"
    assert "thermal" in rows_by_area
    assert rows_by_area["thermal"]["label"] == "Live biology thermal compatibility"
    assert rows_by_area["thermal"]["state"] == "warning"
    assert rows_by_area["thermal"]["display_state"] == "WORKAROUND"
    assert rows_by_area["thermal"]["is_backed"] is True
    assert rows_by_area["mechanical"]["state"] == "not_run"
    assert rows_by_area["mechanical"]["display_state"] == "NO DATA"
    assert rows_by_area["mechanical"]["is_backed"] is False
    assert rows_by_area["data"]["state"] == "warning"
    assert rows_by_area["data"]["display_state"] == "WORKAROUND"
    assert rows_by_area["data"]["is_backed"] is True
    assert rows_by_area["deorbit"]["state"] == "failed"
    assert rows_by_area["deorbit"]["display_state"] == "FAIL"
    assert rows_by_area["deorbit"]["is_backed"] is True
    assert any(reason == "Deorbit and disposal compatibility: FAIL" for reason in payload["decision_reasons"])
    assert "conops_timeline" not in payload
    assert "conops_basis" not in payload
    assert isinstance(payload["open_interface_challenges"], list)

    v2_response = client.get("/api/v2/architecture/compatibility", params={"uq_mode": "range"})

    assert v2_response.status_code == 200
    v2_payload = v2_response.json()
    assert v2_payload["schema_version"] == "2.0"
    assert v2_payload["selected_concept"] == "Hosted_IOD"
    assert "selected_architecture" not in v2_payload
    assert v2_payload["compatibility_rows"] == payload["compatibility_rows"]


def test_architecture_compatibility_endpoint_omits_conops_payload(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    compatibility = client.get("/api/v2/architecture/compatibility", params={"uq_mode": "range"})

    assert compatibility.status_code == 200
    payload = compatibility.json()
    assert payload["decision"] == "incompatible"
    assert payload["decision_reasons"] == ["Deorbit and disposal compatibility: FAIL"]
    assert "conops_timeline" not in payload
    assert "conops_basis" not in payload


def test_architecture_compatibility_handles_guidance_without_recovery_targeting(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store = ResultStore.load_json(store_path)
    store.add(
        AnalysisResultRecord(
            id="safety.return_vehicle_guidance_targeting",
            module_id="safety.return_vehicle_guidance_targeting.low",
            status=AnalysisStatus.warning,
            values={"guidance_authority_open": True},
            warnings=["Guidance authority remains open."],
        )
    )
    store.write_json(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get(
        "/api/v2/architecture/compatibility",
        params={
            "concept": "Hosted Demonstrator",
            "launch_vehicle": "Falcon 9 Transporter",
            "host_platform_key": "AAC Clyde Space::EPIC 6U + PM200",
            "uq_mode": "distribution",
        },
    )

    assert response.status_code == 200
    closure = client.get(
        "/api/v2/mission/closure-evidence",
        params={"concept": "Hosted Demonstrator", "uq_mode": "distribution"},
    )
    assert closure.status_code == 200
    driver_rows = closure.json()["driver_rows"]
    assert {row["key"] for row in driver_rows} >= {
        "return_vehicle_guidance_targeting"
    }
    assert "azores_recovery_targeting" not in {row["key"] for row in driver_rows}


def test_architecture_compatibility_host_platform_query_changes_accommodation_basis(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_mission_orbit_options_input(mission_path)
    mission_payload = json.loads(mission_path.read_text())
    mission_payload["mission_phases"] = [
        {"id": phase_id, "label": phase_id.title()}
        for phase_id in ("launch", "orbit", "deorbit", "entry", "descent")
    ]
    mission_path.write_text(json.dumps(mission_payload))
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    endurosat = client.get(
        "/api/v2/architecture/compatibility",
        params={"host_platform_key": "EnduroSat::8U Platform + IFM Nano"},
    )
    clyde = client.get(
        "/api/v2/architecture/compatibility",
        params={"host_platform_key": "AAC Clyde Space::EPIC 6U + PM200"},
    )

    assert endurosat.status_code == 200
    assert clyde.status_code == 200
    endurosat_payload = endurosat.json()
    clyde_payload = clyde.json()
    assert endurosat_payload["selected_host_platform_key"] == "EnduroSat::8U Platform + IFM Nano"
    assert clyde_payload["selected_host_platform_key"] == "AAC Clyde Space::EPIC 6U + PM200"
    endurosat_basis = {row["key"]: row for row in endurosat_payload["accommodation_basis"]}
    clyde_basis = {row["key"]: row for row in clyde_payload["accommodation_basis"]}
    assert "4.00 U" in endurosat_basis["volume"]["platform_basis"]
    assert "3.00 U" in clyde_basis["volume"]["platform_basis"]
    assert "40.00 W" in endurosat_basis["power"]["platform_basis"]
    assert "15.00 W" in clyde_basis["power"]["platform_basis"]


def test_conops_endpoint_returns_shared_phase_mode_trace_payload(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get(
        "/api/v2/conops",
        params={
            "uq_mode": "range",
            "launch_vehicle": "Falcon 9 Transporter",
            "host_platform_key": "EnduroSat::8U Platform + IFM Nano",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["uq_mode"] == "range"
    assert payload["evidence_authority"] == "legacy_adapter"
    assert payload["legacy_adapter_id"] == "mission_phases_v1"
    assert "selected_architecture" not in payload
    assert payload["selected_concept"] == "Hosted_IOD"
    assert payload["selected_launch_vehicle"] == "Falcon 9 Transporter"
    assert payload["selected_host_platform_key"] == "EnduroSat::8U Platform + IFM Nano"
    assert isinstance(payload["analysis_stack"], dict)
    assert len(payload["phases"]) >= 1
    assert len(payload["modes"]) >= 1
    assert isinstance(payload["trace_links"], list)
    assert len(payload["trace_links"]) >= 1
    assert isinstance(payload["interface_rows"], list)
    assert len(payload["interface_rows"]) >= 1
    assert payload["interface_rows"][0]["display_state"] in {
        "PASS",
        "OPEN",
        "WORKAROUND",
        "FAIL",
        "NO DATA",
    }
    assert isinstance(payload["interface_rows"][0]["is_backed"], bool)
    assert len(payload["timeline"]) >= 1
    assert payload["timeline"][0]["timing_basis"] in {
        "actual",
        "estimated",
        "duration-derived",
        "ordinal-only",
        "no-data",
    }
    assert isinstance(payload["open_actions"], list)
    assert isinstance(payload["data_quality_notes"], list)
    visibility_readiness = payload["visibility_readiness"]
    assert visibility_readiness["operational_verdict"] == "OPEN"
    assert visibility_readiness["geometry_verdict"] == "CONTACT_AVAILABLE"
    assert "verdict" not in visibility_readiness
    assert visibility_readiness["confidence"] == "low"
    assert visibility_readiness["contact_windows_per_day"] is None
    assert visibility_readiness["cadence_source"] is None
    assert visibility_readiness["geometry_result_id"] == "mission.visibility_contact_windows"
    assert visibility_readiness["geometry_station_count"] == 2
    assert visibility_readiness["geometry_station_ids"] == ["Shetland", "Svalbard"]
    assert visibility_readiness["geometry_sample_basis"] == "analysis_sample"
    assert visibility_readiness["best_sample_contact_minutes"] == pytest.approx(18.0)
    assert visibility_readiness["stations_with_contact_count"] == 5
    assert visibility_readiness["geometry_station_rows"] == [
        {
            "station_id": "Svalbard",
            "sample_contact_minutes": 23.5,
            "sample_window_count": 5,
            "max_elevation_deg": 41.0,
        },
        {
            "station_id": "Shetland",
            "sample_contact_minutes": 18.0,
            "sample_window_count": 4,
            "max_elevation_deg": 35.0,
        },
    ]
    assert visibility_readiness["window_population_count"] == 9
    assert visibility_readiness["window_population_source"] == (
        "mission.visibility_contact_windows.station_summaries[*].window_count"
    )
    assert visibility_readiness["time_basis"] == "not_available"
    assert visibility_readiness["contact_minutes_per_window"] == pytest.approx(12.0)
    assert visibility_readiness["contact_minutes_per_day"] is None
    assert visibility_readiness["contact_minutes_per_day_source"] is None
    assert visibility_readiness["link_result_id"] == "system.comms_link_margin"
    assert visibility_readiness["link_status"] == "valid"
    assert visibility_readiness["data_return_result_id"] == "system.science_return"
    assert visibility_readiness["data_return_status"] == "warning"
    assert visibility_readiness["data_return_verdict"] == "OPEN"
    assert visibility_readiness["commandability_coverage"] == "OPEN"
    assert visibility_readiness["payload_comms_coverage"] == "OPEN"
    assert "scenario.conops.commandability_roles" in visibility_readiness["missing_inputs"]
    assert "scenario.conops.payload_data_services" in visibility_readiness["missing_inputs"]
    assert isinstance(visibility_readiness["assumptions"], list)
    assert isinstance(visibility_readiness["limitations"], list)
    assert "contact_windows_per_day" in visibility_readiness["critical_blocker"]

    science_return = client.get(
        "/api/v2/payload/science-return",
        params={"uq_mode": "range"},
    )
    assert science_return.status_code == 200
    science_payload = science_return.json()
    assert visibility_readiness["operational_period_days"] == science_payload[
        "operational_period_days"
    ]
    assert visibility_readiness["contact_windows_per_day"] == science_payload[
        "contact_windows_per_day"
    ]
    assert visibility_readiness["contact_minutes_per_window"] == science_payload[
        "contact_duration_min"
    ]
    assert visibility_readiness["contact_minutes_per_day"] == science_payload[
        "contact_minutes_per_day"
    ]
    assert visibility_readiness["time_basis"] == science_payload["contact_time_basis"]

    v2_response = client.get(
        "/api/v2/conops",
        params={
            "uq_mode": "range",
            "launch_vehicle": "Falcon 9 Transporter",
            "host_platform_key": "EnduroSat::8U Platform + IFM Nano",
        },
    )

    assert v2_response.status_code == 200
    v2_payload = v2_response.json()
    assert v2_payload["schema_version"] == "2.0"
    assert v2_payload["selected_concept"] == "Hosted_IOD"
    assert "selected_architecture" not in v2_payload
    assert v2_payload["phases"] == payload["phases"]


def test_conops_v2_hosted_fixture_uses_passive_decay_scenario_timeline() -> None:
    root = Path(__file__).parents[2]
    fixture = root / "tests/fixtures/mission_scenarios/platform_result_hosted_cubelab_iod.json"
    client = TestClient(create_app(result_store_path=fixture, mission_path=root / "MISSION.yaml"))

    response = client.get("/api/v2/conops")

    assert response.status_code == 200, response.json()
    assert response.json()["evidence_authority"] == "scenario_definition"
    assert response.json()["legacy_adapter_id"] is None
    phases = {phase["phase_id"]: phase for phase in response.json()["phases"]}
    assert list(phases) == ["p_science", "p_deorbit", "p_decay", "p_disposal"]
    assert phases["p_science"]["duration_days"] == pytest.approx(30.0)
    assert phases["p_science"]["data_generated_mb"] is not None
    assert phases["p_decay"]["duration_lower_days"] is not None
    assert phases["p_decay"]["duration_upper_days"] is not None
    assert phases["p_decay"]["duration_days"] is None
    assert phases["p_science"]["body_id"] == "primary"
    assert phases["p_science"]["phase_kind"] == "on_orbit"
    assert phases["p_science"]["services"]["power"]["kind"] == "host_provided"
    assert phases["p_science"]["roles"]["operator"] == "legacy"
    assert phases["p_deorbit"]["predecessor_ids"] == ["p_science"]
    visibility_readiness = response.json()["visibility_readiness"]
    assert visibility_readiness["commandability_coverage"] == "COVERED"
    assert visibility_readiness["commandability_phase_ids"] == ["p_science"]
    assert visibility_readiness["payload_comms_coverage"] == "COVERED"
    assert visibility_readiness["payload_comms_phase_ids"] == ["p_science"]
    assert visibility_readiness["data_return_result_id"] == "system.science_return"
    assert visibility_readiness["data_return_status"] == "warning"
    assert visibility_readiness["data_return_verdict"] == "OPEN"
    assert visibility_readiness["missing_inputs"] == [
        "system.science_return.contact_windows_per_day"
    ]
    trace_phases: dict[str, list[str]] = {}
    for row in response.json()["trace_links"]:
        trace_phases.setdefault(row["key"].rsplit(":", 1)[0], []).append(row["phase_id"])
    assert trace_phases == {
        "payload-thermal": ["p_science", "p_deorbit"],
        "comms-downlink": ["p_science"],
        "entry-survivability": ["p_deorbit", "p_decay", "p_disposal"],
    }


def test_conops_rejects_an_unresolvable_declared_scenario(tmp_path: Path) -> None:
    store = ResultStore(
        run_metadata={
            "selected_scenario": {
                "slug": "missing_scenario",
                "configuration": "missing_configuration",
            }
        }
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)

    response = TestClient(
        create_app(result_store_path=store_path, mission_path=Path("MISSION.yaml"))
    ).get("/api/v2/conops")

    assert response.status_code == 422
    assert "cannot choose an authority" in response.json()["detail"]


def test_conops_endpoint_rejects_unknown_linked_operational_state(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    mission_payload = json.loads(mission_path.read_text())
    mission_payload["mission_phases"] = [
        {
            "id": "launch",
            "label": "Launch",
        },
        {
            "id": "orbit",
            "label": "Orbit",
            "linked_operational_states": ["UNKNOWN_MODE"],
        },
        {
            "id": "deorbit",
            "label": "De-orbit",
        },
        {
            "id": "entry",
            "label": "Entry",
        },
        {
            "id": "descent",
            "label": "Descent",
        },
    ]
    mission_path.write_text(json.dumps(mission_payload))
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/conops")

    assert response.status_code == 422
    assert "UNKNOWN_MODE" in response.json()["detail"]


def test_conops_endpoint_rejects_unknown_active_in_phase_reference(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    mission_payload = json.loads(mission_path.read_text())
    mission_payload["mission_phases"] = [{"id": "integration", "label": "Integration"}]
    mission_path.write_text(json.dumps(mission_payload))
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/conops")

    assert response.status_code == 422
    assert "active_in_phases" in response.json()["detail"]


def test_conops_endpoint_free_flyer_bus_uses_shared_operational_states(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store_payload = json.loads(store_path.read_text())
    store_payload["run_metadata"]["selected_architecture"] = "free_flyer_bus"
    store_payload["run_metadata"]["selected_concept"] = "Free_Flyer_Bus"
    store_path.write_text(json.dumps(store_payload))
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    mission_payload = json.loads(mission_path.read_text())
    missions = mission_payload.get("missions")
    shared_states = None
    if isinstance(missions, list):
        for row in missions:
            if not isinstance(row, dict):
                continue
            states = row.get("operational_states")
            if shared_states is None and isinstance(states, list):
                shared_states = states
            if row.get("name") == "Free_Flyer_Bus":
                if isinstance(states, list):
                    shared_states = states
                row.pop("operational_states", None)
    if isinstance(shared_states, list):
        mission_payload["operational_states"] = shared_states
    mission_path.write_text(json.dumps(mission_payload))
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get(
        "/api/v2/conops",
        params={
            "concept": "Free_Flyer_Bus",
            "launch_vehicle": "Falcon 9 Transporter",
            "host_platform_key": "Open Cosmos::Ossie Bus",
            "uq_mode": "distribution",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["selected_concept"] == "Free_Flyer_Bus"
    assert len(payload["modes"]) >= 1
    assert any(mode["mode_id"] == "IDLE_HOLD" for mode in payload["modes"])


def test_conops_endpoint_rejects_unknown_concurrent_phase_reference_without_duration(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    mission_payload = json.loads(mission_path.read_text())
    mission_payload["mission_phases"] = [
        {"id": "orbit", "label": "Orbit", "duration_days": 10.0},
        {
            "id": "downlink_maintenance",
            "label": "Downlink / Maintenance",
            "concurrent_with": "UNKNOWN_PHASE",
        },
    ]
    mission_path.write_text(json.dumps(mission_payload))
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/conops")

    assert response.status_code == 422
    assert "UNKNOWN_PHASE" in response.json()["detail"]


def test_architecture_compatibility_endpoint_rejects_unknown_linked_operational_state(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    mission_payload = json.loads(mission_path.read_text())
    mission_payload["mission_phases"] = [
        {
            "id": "launch",
            "label": "Launch",
        },
        {
            "id": "orbit",
            "label": "Orbit",
            "linked_operational_states": ["UNKNOWN_MODE"],
        },
        {
            "id": "deorbit",
            "label": "De-orbit",
        },
        {
            "id": "entry",
            "label": "Entry",
        },
        {
            "id": "descent",
            "label": "Descent",
        },
    ]
    mission_path.write_text(json.dumps(mission_payload))
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get("/api/v2/architecture/compatibility")

    assert response.status_code == 422
    assert "UNKNOWN_MODE" in response.json()["detail"]


def test_trajectory_story_plot_uses_host_theoretical_deorbit_for_decay_start(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    _write_plot_datasets(tmp_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get(
        "/api/v2/plots/mission/trajectory-story",
        params={"mode": "range", "concept": "Hosted_IOD"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["plot_id"] == "mission.trajectory_story"
    trace_names = {
        trace.get("name")
        for trace in payload["figure"]["data"]
        if isinstance(trace, dict) and isinstance(trace.get("name"), str)
    }
    assert any("Solar max activity" in name for name in trace_names)
    assert any("Cd uncertainty envelope" in name for name in trace_names)
    assert any(
        (
            "host cubesat theoretical deorbit capability" in note
            or "continuous low-thrust spiral propagation" in note
        )
        for note in payload.get("notes", [])
    )


def test_trajectory_story_plot_switches_with_requested_concept(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store = ResultStore.load_json(store_path)
    lifetime = store.require("mission.orbital_lifetime")
    lifetime.values.pop("ballistic_coefficient_kg_m2", None)
    store.write_json(store_path)

    mission_path = tmp_path / "MISSION.yaml"
    mission_path.write_text(
        json.dumps(
            {
                "shared": {
                    "orbit_alt_km": {"value": 550.0},
                    "average_power_W": 15.0,
                },
                "cubesat_platforms": [
                    {
                        "vendor": "EnduroSat",
                        "model": "8U Platform + IFM Nano",
                        "form_factor": "8U",
                        "available_payload_volume_U": 4.0,
                        "max_prop_kg": 0.22,
                        "isp_s": 3000.0,
                        "avg_power_W": 30.0,
                        "orbit_alt_km": 550.0,
                    }
                ],
                "missions": [
                    {
                        "name": "Hosted_IOD",
                        "architecture": "hosted_cubelab_iod",
                        "payload_mass_kg": 1.4,
                        "diameter_m": 0.20,
                        "cd": 1.55,
                        "reentry_kit": {
                            "entry_kit_mass_kg": 1.65,
                            "forebody": {"tps_material": "P50"},
                        },
                    },
                    {
                        "name": "Free_Flyer_Bus",
                        "architecture": "free_flyer_bus",
                        "payload_mass_kg": 95.0,
                        "diameter_m": 1.05,
                        "cd": 1.20,
                        "reentry_kit": {
                            "entry_kit_mass_kg": 24.0,
                            "forebody": {"tps_material": "HARLEM"},
                        },
                    },
                ],
            }
        )
    )
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    hosted = client.get(
        "/api/v2/plots/mission/trajectory-story",
        params={"concept": "Hosted_IOD", "mode": "range"},
    )
    free_flyer = client.get(
        "/api/v2/plots/mission/trajectory-story",
        params={"concept": "Free_Flyer_Bus", "mode": "range"},
    )

    assert hosted.status_code == 200
    assert free_flyer.status_code == 200
    hosted_payload = hosted.json()
    free_payload = free_flyer.json()
    assert hosted_payload["concept"] == "Hosted_IOD"
    assert free_payload["concept"] == "Free_Flyer_Bus"

    def _trace_y(payload: dict, trace_name: str) -> list[float]:
        figure = payload.get("figure", {})
        data = figure.get("data", [])
        for trace in data:
            if isinstance(trace, dict) and trace.get("name") == trace_name:
                y = trace.get("y") or []
                return [float(v) for v in y]
        return []

    hosted_mean = _trace_y(hosted_payload, "Solar mean activity (baseline Cd)")
    free_mean = _trace_y(free_payload, "Solar mean activity (baseline Cd)")
    assert hosted_mean, "hosted trajectory story missing mean solar decay trace"
    assert free_mean, "free-flyer trajectory story missing mean solar decay trace"
    assert hosted_mean != free_mean


def test_mission_closure_evidence_endpoint_returns_driver_chain_payload(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    _write_plot_datasets(tmp_path)
    mission_path = tmp_path / "MISSION.yaml"
    _write_hosted_mission_input(mission_path)
    client = TestClient(create_app(result_store_path=store_path, mission_path=mission_path))

    response = client.get(
        "/api/v2/mission/closure-evidence",
        params={"concept": "Hosted_IOD", "uq_mode": "distribution"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["uq_mode"] == "distribution"
    assert "selected_architecture" not in payload
    assert payload["selected_concept"] == "Hosted_IOD"
    assert payload["verdict"] in {"OPEN", "HOLD", "CLOSED"}
    assert "de-orbit authority" in payload["principal_question"].lower()
    assert len(payload["driver_rows"]) >= 5
    assert len(payload["selected_scenario_assumptions"]) >= 3
    assert any(
        row["key"] == "deorbit_model_basis"
        for row in payload["selected_scenario_assumptions"]
    )
    assert any(row["key"] == "deorbit_authority" for row in payload["driver_rows"])
    assert any(row["key"] == "natural_decay_uncertainty" for row in payload["driver_rows"])
    assert payload["orbit_access"]["launch_provider"] == "Rocket Lab"
    assert payload["orbit_access"]["selected_platform_vendor"] == "EnduroSat"
    assert "selected_platform_thrust_n" in payload["orbit_access"]
    assert "selected_platform_burn_power_w" in payload["orbit_access"]
    assert payload["visibility_handoff_result_id"] == "mission.visibility_contact_windows"
    assert payload["safety_handoff_result_id"] == "regulatory.debris_lifetime"

    v2_response = client.get(
        "/api/v2/mission/closure-evidence",
        params={"concept": "Hosted_IOD", "uq_mode": "distribution"},
    )

    assert v2_response.status_code == 200
    v2_payload = v2_response.json()
    assert v2_payload["schema_version"] == "2.0"
    assert v2_payload["evidence_authority"] == "legacy_adapter"
    assert v2_payload["legacy_adapter_id"] == "mission_closure_v1"
    assert v2_payload["selected_concept"] == "Hosted_IOD"
    assert v2_payload["selected_scenario"] is None
    assert "selected_architecture" not in v2_payload
    assert v2_payload["driver_rows"] == payload["driver_rows"]


def test_reentry_safety_is_not_applicable_to_data_only_scenario(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store = ResultStore.load_json(store_path)
    store.run_metadata["selected_scenario"] = {
        "slug": "hosted_reentry",
        "configuration": "data_only",
    }
    store.write_json(store_path)
    client = TestClient(create_app(result_store_path=store_path))

    evidence = client.get("/api/v2/safety/reentry-evidence")
    plot = client.get("/api/v2/plots/safety/reentry-dispersion")

    assert evidence.status_code == 404
    assert plot.status_code == 404
    assert evidence.json()["detail"] == (
        "Re-entry Safety is not applicable to the selected scenario"
    )
    assert plot.json() == evidence.json()


def test_selected_scenario_cannot_use_unscoped_reentry_fallback(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store = ResultStore.load_json(store_path)
    store.run_metadata["selected_scenario"] = {
        "slug": "missing_scenario",
        "configuration": "missing",
    }
    store.write_json(store_path)
    client = TestClient(create_app(result_store_path=store_path))

    response = client.get("/api/v2/safety/reentry-evidence")

    assert response.status_code == 500
    assert response.json()["detail"] == (
        "selected scenario definition is unavailable; projection cannot choose an authority"
    )


def test_native_controlled_return_rejects_legacy_mission_trajectory_plots(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store = ResultStore.load_json(store_path)
    store.run_metadata["selected_scenario"] = {
        "slug": "hosted_reentry",
        "configuration": "controlled_land_recovery",
    }
    store.write_json(store_path)
    client = TestClient(create_app(result_store_path=store_path))

    responses = [
        client.get("/api/v2/plots/mission/groundtrack"),
        client.get("/api/v2/plots/mission/entry-profile"),
        client.get("/api/v2/plots/mission/trajectory-story"),
    ]

    assert {response.status_code for response in responses} == {404}
    assert {response.json()["detail"] for response in responses} == {
        "legacy mission trajectory plot is not applicable to the native controlled-return projection"
    }


def test_safety_reentry_evidence_endpoint_returns_coupling_payload(tmp_path: Path) -> None:
    store_path = tmp_path / "platform_result_store.json"
    _write_hosted_store(store_path)
    store = ResultStore.load_json(store_path)
    store.run_metadata["selected_scenario"] = {
        "slug": "bus_capsule_return",
        "configuration": "mira",
    }
    store.write_json(store_path)
    client = TestClient(create_app(result_store_path=store_path))

    response = client.get(
        "/api/v2/safety/reentry-evidence",
        params={"concept": "Hosted_IOD"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["evidence_authority"] == "legacy_adapter"
    assert payload["legacy_adapter_id"] == "controlled_return_v1"
    assert "selected_architecture" not in payload
    assert payload["selected_concept"] == "Hosted_IOD"
    assert payload["mission_handoff_result_id"] == "mission.visibility_contact_windows"
    assert payload["dispersion_result_id"] == "safety.reentry_dispersion"
    assert "mission.entry_corridor" in payload["eip_source_result_ids"]
    assert "non-localised" in payload["eip_definition"]
    assert "Non-localised" in payload["eip_confidence_basis"]
    assert payload["entry_interface_altitude_km"] == 120.0
    assert payload["eip_sigma_level"] == 2.0
    assert payload["eip_lat_deg"] is None
    assert payload["eip_lon_deg"] is None
    assert payload["nominal_fpa_deg"] is not None
    assert payload["nominal_velocity_ms"] is not None
    assert payload["ballistic_coefficient_kg_m2"] == 32.1
    assert payload["recovery_distance_km"] is None
    assert payload["ellipse_area_km2"] is not None
    assert payload["sigma_north_m"] == payload["sigma_lat_m"]
    assert payload["sigma_east_m"] == payload["sigma_lon_m"]
    assert payload["ellipse_major_sigma_m"] is not None
    assert payload["ellipse_minor_sigma_m"] is not None
    assert payload["ellipse_azimuth_deg"] is not None
    assert payload["ellipse_major_sigma_source"] == "computed_alongtrack"
    assert payload["ellipse_minor_sigma_source"] == "assumed_crosstrack"
    assert payload["ellipse_major_assumption_fraction"] == 0.12
    assert payload["ellipse_minor_assumption_fraction"] == 0.88
    assert payload["ground_track_azimuth_deg"] == 189.4
    assert payload["trajectory_propagation_model"] == "ballistic_zero_lift_3dof"
    assert payload["crosstrack_source"] == "assumed_gaussian_regime_table"

    mission_closure = client.get("/api/v2/mission/closure-evidence")
    assert mission_closure.status_code == 200
    assert mission_closure.json()["evidence_authority"] == "legacy_adapter"
    assert mission_closure.json()["legacy_adapter_id"] == "controlled_return_v1"

    v2_response = client.get(
        "/api/v2/safety/reentry-evidence",
        params={"concept": "Hosted_IOD"},
    )

    assert v2_response.status_code == 200
    v2_payload = v2_response.json()
    assert v2_payload["schema_version"] == "2.0"
    assert v2_payload["selected_concept"] == "Hosted_IOD"
    assert v2_payload["selected_scenario"] == {
        "slug": "bus_capsule_return",
        "configuration": "mira",
    }
    assert "selected_architecture" not in v2_payload
    assert v2_payload["eip_source_result_ids"] == payload["eip_source_result_ids"]
    assert payload["assumed_crosstrack_sigma_m"] == 220.0
    assert payload["dispersion_attempted_sample_count"] == 48
    assert payload["dispersion_excluded_sample_count"] == 8
    assert "skip-out/non-impact" in str(payload["dispersion_tail_handling_policy"])
    assert "conditional on retained impact samples" in str(payload["dispersion_tail_handling_policy"])
    assert payload["sample_count"] == 40
    assert payload["feasible_count"] == 38
    assert payload["expected_casualty_threshold"] == 1.0e-4
    assert "population_zones" in payload
    assert isinstance(payload["population_zones"], list)
    assert payload["population_zones"] == []
    assert payload["population_zone"] is None
    assert isinstance(payload.get("notes"), list)
    assert any("no recovery target" in note for note in payload["notes"])


def test_irv_api_exposes_launch_driven_azores_targeting_chain(tmp_path: Path) -> None:
    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        Path("data/analysis_stacks/default.yaml"),
        {
            "scenario_slug": "integrated_return_vehicle",
            "scenario_configuration": "replaceable_tps",
            "selected_propulsion_system_key": "dawn_sd70",
            "selected_launch_vehicle": "Falcon 9 Transporter",
        },
    )
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)
    client = TestClient(
        create_app(result_store_path=store_path, mission_path=Path("MISSION.yaml"))
    )

    closure = client.get("/api/v2/mission/closure-evidence")
    assert closure.status_code == 200
    targeting = closure.json()["recovery_targeting"]
    assert targeting["zone_id"] == "azores_maritime_recovery_zone"
    assert targeting["selected_launch_vehicle"] == "Falcon 9 Transporter"
    assert targeting["selected_orbit_altitude_km"] == pytest.approx(525.0)
    assert targeting["selected_orbit_inclination_deg"] == pytest.approx(97.5)
    assert targeting["plane_access"] is True
    assert targeting["containment_probability"] == pytest.approx(0.1833333333)
    assert targeting["targeting_closed"] is False
    assert "RAAN" in targeting["missing_launch_state_fields"]

    safety = client.get("/api/v2/safety/reentry-evidence")
    assert safety.status_code == 200
    assert safety.json()["recovery_targeting"] == targeting
    guidance = safety.json()["return_vehicle_guidance_targeting"]
    assert guidance["id"] == "safety.return_vehicle_guidance_targeting"
    assert guidance["status"] == "warning"
    assert guidance["values"]["guidance_authority_open"] is True
    assert safety.json()["recovery_lat_deg"] == pytest.approx(36.35)
    assert safety.json()["recovery_lon_deg"] == pytest.approx(-24.65)

    plot = client.get("/api/v2/plots/mission/groundtrack")
    assert plot.status_code == 200
    trace_names = {
        trace.get("name") for trace in plot.json()["figure"].get("data", [])
    }
    assert "Azores Maritime Recovery Zone" in trace_names
    assert "EIP" in trace_names
    assert "Recovery Zone" in trace_names

    physical = client.get("/api/v2/system/physical-evidence")
    assert physical.status_code == 200
    assert physical.json()["return_vehicle_mass_fraction"]["id"] == "system.return_vehicle_mass_fraction"
    assert physical.json()["return_vehicle_subsystem_survivability"]["id"] == "system.return_vehicle_subsystem_survivability"
