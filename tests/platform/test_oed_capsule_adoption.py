"""P7 regression proof for the capsule use of the shared P2–P6 chain."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi.testclient import TestClient

from process.platform.api import create_app
from process.platform.context import AnalysisContext
from process.platform.modules.domain_modules import _has_native_entry_descent_evidence
from process.platform.oed_consumers import capsule_entry_heat_history_evidence
from process.platform.result_store import ResultStore
from process.platform.runner import PlatformRunner
from process.platform.scenario_compiler import compile_legacy_scenarios


def _pioneer_store() -> ResultStore:
    return PlatformRunner(enforce_claim_coverage=False).run(
        "MISSION.yaml",
        "data/analysis_stacks/default.yaml",
        {"scenario_slug": "bus_capsule_return", "scenario_configuration": "pioneer"},
    )


def test_p7_capsule_reexecutes_the_shared_coupled_oed_chain_without_bus_leakage() -> None:
    store = _pioneer_store()

    burn = store.require("mission.burn_execution.capsule")
    entry = store.require("mission.entry_descent.capsule")
    descent = store.require("safety.landing_containment.capsule")
    coupled = store.require("mission.coupled_dispersion.capsule")

    assert burn.values["body_id"] == entry.values["body_id"] == "capsule"
    assert entry.values["skip_out_count"] == 0
    assert entry.values["duration_limit_exceeded_count"] == 0
    assert descent.values["body_id"] == coupled.values["body_id"] == "capsule"
    assert coupled.values["parent_population_count"] > 0
    assert coupled.values["attempted_sample_count"] == 64
    assert sum(coupled.values["terminal_outcome_counts"].values()) == 64
    assert coupled.provenance["model_version"] == "oed-p6-coupled-dispersion-v1"
    assert coupled.dependencies == [
        "mission.burn_execution.capsule",
        "mission.entry_descent.capsule",
        "safety.landing_containment.capsule",
    ]
    assert not any(record.id.startswith("mission.coupled_dispersion.bus") for record in store.records)
    assert not store.has("mission.entry_trajectory")
    assert not store.has("mission.entry_corridor")
    assert not store.has("mission.deorbit_disposal")
    assert not store.has("safety.reentry_dispersion")
    future_body_store = ResultStore()
    for record in store.records:
        future_body_store.add(
            record.model_copy(update={"id": "mission.entry_descent.future_return_body"})
            if record.id == entry.id
            else record
        )
    assert _has_native_entry_descent_evidence(
        cast(AnalysisContext, SimpleNamespace(result_store=future_body_store))
    )
    heat_history = store.require("mission.entry_tps")
    survivability = store.require("system.return_vehicle_subsystem_survivability")
    assert heat_history.module_id == "mission.oed_entry_heat_history.projection"
    assert heat_history.dependencies == ["mission.entry_descent.capsule"]
    assert heat_history.values["source_entry_record_id"] == entry.id
    assert heat_history.values["source_entry_model_version"] == entry.values["model_version"]
    assert heat_history.values["fidelity_rung"] == "F0"
    mutated_values = deepcopy(entry.values)
    mutated_values["samples"][0]["heat_load_j_m2"] = float(heat_history.values["total_heat_load_j_m2"]) * 2.0
    mutated_heat_history = capsule_entry_heat_history_evidence(entry.model_copy(update={"values": mutated_values}))
    assert mutated_heat_history.values["total_heat_load_j_m2"] == pytest.approx(
        float(heat_history.values["total_heat_load_j_m2"]) * 2.0
    )
    with pytest.raises(ValueError, match="mission.entry_descent.capsule"):
        capsule_entry_heat_history_evidence(entry.model_copy(update={"id": "mission.entry_descent.bus"}))
    assert survivability.dependencies == [
        "mission.entry_tps",
        "system.power_budget",
        "system.mass_budget",
    ]
    assert (
        store.require("mission.terminal_disposition.bus.p_bus_disposal").values["disposition_kind"] == "passive_decay"
    )


def test_p7_capsule_projects_shared_evidence_through_existing_mission_surfaces(tmp_path: Path) -> None:
    store = _pioneer_store()
    store_path = tmp_path / "platform_result_store.json"
    store.write_json(store_path)
    client = TestClient(create_app(result_store_path=store_path))

    access = client.get("/api/v2/mission/orbit-access")
    burn = client.get("/api/v2/mission/burn-execution")
    entry = client.get("/api/v2/mission/geographic-entry")
    descent = client.get("/api/v2/mission/geographic-descent")
    coupled = client.get("/api/v2/mission/coupled-dispersion")
    tps = client.get("/api/v2/entry/tps-evidence")

    assert all(response.status_code == 200 for response in (access, burn, entry, descent, coupled, tps))
    assert access.json()["body_id"] == "capsule"
    assert burn.json()["body_id"] == "capsule"
    assert entry.json()["body_id"] == "capsule"
    assert descent.json()["body_id"] == "capsule"
    assert coupled.json()["body_id"] == "capsule"
    assert tps.json()["fidelity_rung"] == "F0"
    assert tps.json()["fidelity_method"] == "p4_geographic_entry_heat_history_envelope"
    assert "P4 trajectory heat-history envelope" in tps.json()["fidelity_label"]


def test_p7_integrated_return_vehicle_remains_explicitly_unmigrated_at_f0() -> None:
    integrated = next(
        scenario for scenario in compile_legacy_scenarios() if scenario.resolved.key.slug == "integrated_return_vehicle"
    )
    deorbit = next(phase for phase in integrated.resolved.definition.phases if phase.kind == "deorbit_burn")

    assert "finite_burn_screening" not in deorbit.state
    assert not integrated.resolved.definition.native_output_contract.bindings
    assert not integrated.resolved.instance.stack_overlay.removed_module_ids
