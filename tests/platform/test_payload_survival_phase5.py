from __future__ import annotations

from pathlib import Path

from process.platform.api import _system as api_system_module
from process.platform.api import _thermal_interface as api_thermal_module
from process.platform.runner import PlatformRunner
from schema.analysis_contracts import AnalysisStatus


def _write_phase5_stack(path: Path) -> None:
    path.write_text(
        "schema_version: '1.0'\n"
        "name: payload-phase5-stack\n"
        "modules:\n"
        "  mission:\n"
        "    visibility_contact_windows: mission.visibility_contact_windows.low\n"
        "  system:\n"
        "    payload_thermal_control: system.payload_thermal_control.low\n"
        "    comms_link_margin: system.comms_link_margin.low\n"
        "    science_return: system.science_return.low\n"
    )


def test_science_return_hosted_m1_is_open_when_contact_cadence_unsourced(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_phase5_stack(stack_path)

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only", "selected_concept": "Hosted_IOD"},
    )
    record = store.require("system.science_return")

    assert record.status in {AnalysisStatus.warning, AnalysisStatus.valid}
    assert record.values.get("science_verdict") == "OPEN"
    assert record.values.get("mvp_returns") is None
    assert record.values.get("contact_windows_per_day") is None
    storage_series = record.values.get("storage_series")
    assert isinstance(storage_series, list)
    assert len(storage_series) > 1
    actions = record.values.get("open_actions")
    assert isinstance(actions, list)
    assert any("Host cadence unsourced" in str(action) for action in actions)


def test_payload_thermal_cases_publish_regime_and_situation_descriptors(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_phase5_stack(stack_path)

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {"scenario_slug": "hosted_reentry", "scenario_configuration": "data_only", "selected_concept": "Hosted_IOD"},
    )
    thermal = store.require("system.payload_thermal_control")
    rows = thermal.values.get("thermal_cases")
    assert isinstance(rows, list)
    assert len(rows) > 0
    first = rows[0]
    assert isinstance(first, dict)
    assert isinstance(first.get("regime"), str)
    assert str(first.get("regime")).strip() != ""
    assert isinstance(first.get("situation"), str)
    assert str(first.get("situation")).strip() != ""
    assert isinstance(first.get("operating_mode"), str)
    assert isinstance(first.get("heater_enabled"), bool)


def test_payload_thermal_cases_publish_provider_kind_and_authority_fields(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_phase5_stack(stack_path)

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "selected_concept": "Hosted_IOD",
            "thermal_fidelity": "analytic_orbital_flux",
        },
    )
    thermal = store.require("system.payload_thermal_control").values
    rows = thermal.get("thermal_cases")
    assert isinstance(rows, list)
    assert len(rows) > 0
    first = rows[0]
    assert isinstance(first, dict)
    assert first.get("provider_kind") == "host_regulated"
    assert first.get("boundary_source") == "host_interface_declared"
    assert first.get("host_authority_state") == "sourced"
    assert str(thermal.get("host_interface_source") or "").startswith(
        "mission.payload.biological_requirements."
    )
    provider_kinds = thermal.get("provider_kinds")
    assert isinstance(provider_kinds, list)
    assert "host_regulated" in provider_kinds


def test_free_surface_flux_uses_sourced_optics_and_emits_directional_sensitivity(
    tmp_path: Path,
) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_phase5_stack(stack_path)

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "integrated_return_vehicle",
            "scenario_configuration": "replaceable_tps",
            "thermal_fidelity": "analytic_orbital_flux",
        },
    )
    thermal = store.require("system.payload_thermal_control").values

    assert "free_surface_flux" in list(thermal.get("provider_kinds") or [])
    optics_source = str(thermal.get("host_optics_source") or "")
    assert "data/catalogue/thermal/host_optics.yaml" in optics_source
    host_optics = thermal.get("host_optics")
    assert isinstance(host_optics, dict)
    assert float(host_optics.get("radiator_area_m2") or 0.0) > 0.0

    assert thermal.get("free_surface_flux_sensitivity") is None
    sweep_inputs = thermal.get("radiator_sweep_inputs")
    assert isinstance(sweep_inputs, dict)
    assert sweep_inputs.get("architecture") == "free_flyer_inhouse"
    assert sweep_inputs.get("thermal_fidelity_method") == "analytic_orbital_flux"
    optics_payload = sweep_inputs.get("host_boundary_optics")
    assert isinstance(optics_payload, dict)
    assert float(optics_payload.get("radiator_area_m2") or 0.0) > 0.0
    sensitivity = api_thermal_module._build_radiator_sensitivity_payload_from_inputs(
        selected_architecture="free_flyer_inhouse",
        sweep_inputs=sweep_inputs,
    )
    assert isinstance(sensitivity, dict)
    assert sensitivity.get("hot_case_id") == "H1"
    assert sensitivity.get("cold_case_id") == "C1"
    rows = sensitivity.get("rows")
    assert isinstance(rows, list)
    assert len(rows) >= 6

    per_attitude: dict[str, list[dict[str, float]]] = {"nadir": [], "sun_pointing": []}
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        attitude = str(raw.get("attitude") or "").strip()
        if attitude not in per_attitude:
            continue
        radiator = float(raw.get("radiator_area_m2") or 0.0)
        host_mean = float(raw.get("host_mean_K") or 0.0)
        hot_margin = float(raw.get("hot_margin_K") or 0.0)
        cold_margin = float(raw.get("cold_margin_K") or 0.0)
        per_attitude[attitude].append(
            {
                "radiator": radiator,
                "host_mean": host_mean,
                "hot_margin": hot_margin,
                "cold_margin": cold_margin,
            }
        )

    assert len(per_attitude["nadir"]) >= 3
    assert len(per_attitude["sun_pointing"]) >= 3

    for attitude, samples in per_attitude.items():
        ordered = sorted(samples, key=lambda item: item["radiator"])
        assert ordered[-1]["host_mean"] <= ordered[0]["host_mean"], attitude
        assert ordered[-1]["hot_margin"] >= ordered[0]["hot_margin"], attitude
        assert ordered[-1]["cold_margin"] <= ordered[0]["cold_margin"], attitude

    nominal_radiator = float(sensitivity.get("nominal_radiator_area_m2") or 0.0)
    nadir_nominal = min(
        per_attitude["nadir"],
        key=lambda item: abs(item["radiator"] - nominal_radiator),
    )
    sun_nominal = min(
        per_attitude["sun_pointing"],
        key=lambda item: abs(item["radiator"] - nominal_radiator),
    )
    assert sun_nominal["host_mean"] > nadir_nominal["host_mean"]


def test_hosted_conductance_sensitivity_and_mount_interface_are_emitted(
    tmp_path: Path,
) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_phase5_stack(stack_path)

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "hosted_reentry",
            "scenario_configuration": "data_only",
            "selected_concept": "Hosted_IOD",
            "thermal_fidelity": "analytic_orbital_flux",
        },
    )
    thermal = store.require("system.payload_thermal_control").values

    mount_interface = thermal.get("mount_interface")
    assert isinstance(mount_interface, dict)
    assert int(mount_interface.get("from_node") or -1) == 29
    assert int(mount_interface.get("to_node") or -1) == 30
    assert float(mount_interface.get("g_nominal_W_per_K") or 0.0) > 0.0
    assert "PRIMARY sensitivity driver" in str(mount_interface.get("rationale") or "")

    assert thermal.get("conductance_sensitivity") is None
    sweep_inputs = thermal.get("conductance_sweep_inputs")
    assert isinstance(sweep_inputs, dict)
    assert sweep_inputs.get("architecture") == "hosted_cubelab_iod"
    assert float(sweep_inputs.get("nominal_hot_margin_k") or 0.0) < 0.0
    assert "requirement_envelope.science_quality" in str(
        sweep_inputs.get("biology_limits_source") or ""
    )
    conductance = api_system_module._build_conductance_sensitivity_payload_from_inputs(
        selected_architecture="hosted_cubelab_iod",
        sweep_inputs=sweep_inputs,
    )
    assert isinstance(conductance, dict)
    rows = conductance.get("rows")
    assert isinstance(rows, list)
    assert len(rows) == 3
    by_variant = {
        str(row.get("variant")): row
        for row in rows
        if isinstance(row, dict) and isinstance(row.get("variant"), str)
    }
    assert {"low", "nominal", "high"} <= set(by_variant)
    low = by_variant["low"]
    nominal = by_variant["nominal"]
    high = by_variant["high"]
    assert float(low.get("cold_margin_K") or 0.0) >= float(nominal.get("cold_margin_K") or 0.0)
    assert float(low.get("hot_margin_K") or 0.0) <= float(nominal.get("hot_margin_K") or 0.0)
    assert float(high.get("hot_margin_K") or 0.0) >= float(nominal.get("hot_margin_K") or 0.0)


def test_science_return_free_flyer_exercises_non_placeholder_mvp_path(tmp_path: Path) -> None:
    stack_path = tmp_path / "stack.yaml"
    _write_phase5_stack(stack_path)

    store = PlatformRunner().run(
        Path("MISSION.yaml"),
        stack_path,
        {
            "scenario_slug": "integrated_return_vehicle",
            "scenario_configuration": "replaceable_tps",
        },
    )
    record = store.require("system.science_return")

    assert record.status in {AnalysisStatus.warning, AnalysisStatus.valid}
    verdict = str(record.values.get("science_verdict") or "")
    assert verdict in {"CLOSED", "OPEN", "INFEASIBLE"}
    assert isinstance(record.values.get("mvp_returns"), bool)
    contact_windows = record.values.get("contact_windows_per_day")
    assert isinstance(contact_windows, float)
    assert contact_windows > 0.0
