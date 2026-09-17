"""Tests for process/export.py v4.0 — ExportPayloadV4, assemble_export_v4 (EXPORT-04)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError


# ── Helpers ───────────────────────────────────────────────────────────────────

def _minimal_valid_payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema_version": "4.0",
        "timestamp_utc": "2026-01-01T00:00:00+00:00",
        "snapshot_hash": "abc123",
        "trusted_picture": {
            "selected_scenario": {"slug": "bus_capsule_return", "configuration": "mira"},
            "nominal_total_mass_kg": 120.5,
            "physics_feasible": True,
            "open_cells": 2,
            "closed_cells": 8,
            "gate_status": "AMBER",
        },
        "this_lap": [],
        "blockers": [],
        "gate_readiness": [],
        "external_dependencies": [],
    }
    base.update(overrides)
    return base


def _make_driver_closure_table():
    import datetime
    from analyses.base import DriverClosureCell, DriverClosureRow, DriverClosureTable
    cell = DriverClosureCell(value="test", status="CLOSED", evidence_type="COMPUTED")
    row = DriverClosureRow(driver="biology_minimum", group="MISSION", cells={"free_flyer_tug": cell})
    return DriverClosureTable(
        architectures=["free_flyer_tug"],
        rows=[row],
        generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    )


def _make_nominal_mr():
    from process.mda import MissionResults
    from core.data import Data
    mr = MissionResults(tag="free_flyer_tug", architecture="free_flyer_tug")
    mr.segments["entry"] = Data(feasible=True, total_mass_kg=120.5)
    return mr


# ── ExportPayloadV4 Pydantic model tests ──────────────────────────────────────

def test_pydantic_validation_passes_on_valid_payload():
    from process.export import ExportPayloadV4
    payload = _minimal_valid_payload()
    validated = ExportPayloadV4(**payload)
    assert validated.schema_version == "4.0"


def test_pydantic_validation_fails_on_missing_field():
    from process.export import ExportPayloadV4
    payload = _minimal_valid_payload()
    del payload["trusted_picture"]
    with pytest.raises(ValidationError):
        ExportPayloadV4(**payload)


def test_pydantic_extra_field_raises_validation_error():
    from process.export import ExportPayloadV4
    payload = _minimal_valid_payload(unexpected_field="should_fail")
    with pytest.raises(ValidationError):
        ExportPayloadV4(**payload)


# ── assemble_export_v4 functional tests ───────────────────────────────────────

def test_export_schema_version_is_4(tmp_path: Path):
    from process.export import assemble_export_v4
    mr = _make_nominal_mr()
    table = _make_driver_closure_table()
    result = assemble_export_v4(
        nominal_results={"free_flyer_tug": mr},
        driver_closure_table=table,
        catalogue_dir=Path("data/catalogue"),
        outputs_dir=tmp_path,
        export_path=tmp_path / "whiteboard_export.json",
    )
    assert result["schema_version"] == "4.0"


def test_export_has_all_five_fields(tmp_path: Path):
    from process.export import assemble_export_v4
    mr = _make_nominal_mr()
    table = _make_driver_closure_table()
    result = assemble_export_v4(
        nominal_results={"free_flyer_tug": mr},
        driver_closure_table=table,
        catalogue_dir=Path("data/catalogue"),
        outputs_dir=tmp_path,
        export_path=tmp_path / "whiteboard_export.json",
    )
    for field in ("trusted_picture", "this_lap", "blockers", "gate_readiness", "external_dependencies"):
        assert field in result, f"Missing field: {field}"


def test_export_file_written(tmp_path: Path):
    from process.export import assemble_export_v4
    mr = _make_nominal_mr()
    table = _make_driver_closure_table()
    export_path = tmp_path / "whiteboard_export.json"
    assemble_export_v4(
        nominal_results={"free_flyer_tug": mr},
        driver_closure_table=table,
        catalogue_dir=Path("data/catalogue"),
        outputs_dir=tmp_path,
        export_path=export_path,
    )
    assert export_path.exists()
    written = json.loads(export_path.read_text())
    assert written["schema_version"] == "4.0"


def test_gate_readiness_is_list(tmp_path: Path):
    from process.export import assemble_export_v4
    mr = _make_nominal_mr()
    table = _make_driver_closure_table()
    result = assemble_export_v4(
        nominal_results={"free_flyer_tug": mr},
        driver_closure_table=table,
        catalogue_dir=Path("data/catalogue"),
        outputs_dir=tmp_path,
        export_path=tmp_path / "whiteboard_export.json",
    )
    assert isinstance(result["gate_readiness"], list)


def test_blockers_get_blk_ids(tmp_path: Path):
    """When engagement items have REQUIRED status, they get BLK-01, BLK-02... IDs."""
    from process.export import assemble_export_v4
    from process.mda import MissionResults
    from core.data import Data
    from analyses.arch_evidence import ArchitectureEvidenceSet, EvidenceRecord
    from analyses.arch_evidence import EvidenceQuality, EngagementStatus

    mr = MissionResults(tag="free_flyer_tug", architecture="free_flyer_tug")
    mr.segments["entry"] = Data(feasible=True, total_mass_kg=120.5)
    # Build arch_evidence with a REQUIRED engagement record
    rec = EvidenceRecord(
        driver="operator_licence",
        claim="CAA operator licence required",
        evidence_source="verbal",
        evidence_quality=EvidenceQuality.ASSUMED,
        engagement_required=True,
        owner="CAA",
        engagement_status=EngagementStatus.REQUIRED,
    )
    mr.arch_evidence = ArchitectureEvidenceSet(
        architecture_tag="free_flyer_tug",
        records={"operator_licence": rec},
    )

    table = _make_driver_closure_table()
    result = assemble_export_v4(
        nominal_results={"free_flyer_tug": mr},
        driver_closure_table=table,
        catalogue_dir=Path("data/catalogue"),
        outputs_dir=tmp_path,
        export_path=tmp_path / "whiteboard_export.json",
    )
    blockers = result["blockers"]
    assert len(blockers) >= 1
    assert all(b["id"].startswith("BLK-") for b in blockers)


def test_blockers_empty_when_no_required_items(tmp_path: Path):
    from process.export import assemble_export_v4
    mr = _make_nominal_mr()
    table = _make_driver_closure_table()
    result = assemble_export_v4(
        nominal_results={"free_flyer_tug": mr},
        driver_closure_table=table,
        catalogue_dir=Path("data/catalogue"),
        outputs_dir=tmp_path,
        export_path=tmp_path / "whiteboard_export.json",
    )
    assert result["blockers"] == []


def test_export_input_missing_preserved():
    from process.export import ExportInputMissing
    exc = ExportInputMissing(["outputs/foo.json"])
    assert exc.missing == ["outputs/foo.json"]


# ── Phase 24 / Plan 24-06 — architecture_budgets extractor tests ──────────────
# Tests 4 new None-safe extractors (_extract_cog_budget, _extract_thermal_budget,
# _extract_pointing_budget, _extract_volume_budget) plus the extension of
# _build_architecture_budgets() to include 4 new keys per architecture (D-21).


def _make_mr_phase24(
    arch: str = "free_flyer_inhouse",
    mp: Any = None,
    ptb: Any = None,
    pb: Any = None,
) -> Any:
    """Construct a stub MissionResults with the three Phase 24 fields populated.

    Caller provides the typed Result instances (MassPropertiesResult,
    PayloadThermalBudgetResult, PointingBudgetResult) or None.
    """
    from process.mda import MissionResults
    mr = MissionResults(tag=arch, architecture=arch)
    mr.mass_properties = mp
    mr.payload_thermal_budget = ptb
    mr.pointing_budget = pb
    return mr


def _make_concept_data_phase24(
    arch: str,
    payload_volume_m3: float = 0.002,
    has_payload_bay_compat: bool = False,
) -> dict[str, Any]:
    """Stub concept dict (mimics MissionConcept.model_dump() shape)."""
    d: dict[str, Any] = {
        "architecture": arch,
        "vehicle": {"payload": {"volume_m3": payload_volume_m3}},
    }
    if has_payload_bay_compat:
        d["arch_evidence"] = {
            "payload_bay_compatibility": {
                "claim": "host bay constraint",
                "evidence_quality": "PRELIMINARY",
            }
        }
    return d


class TestPhase24ExportExtractors:
    """Tests for the 4 new architecture_budgets extractors (Plan 24-06)."""

    # ── _extract_cog_budget ──

    def test_extract_cog_budget_returns_dict_of_none_when_mass_properties_is_none(self):
        from process.export import _extract_cog_budget
        mr = _make_mr_phase24(arch="free_flyer_inhouse", mp=None)
        out = _extract_cog_budget(mr)
        assert isinstance(out, dict)
        # Required keys
        assert set(out.keys()) >= {
            "cog_from_datum_m", "cog_wet_from_datum_m",
            "total_dry_mass_kg", "total_wet_mass_kg",
            "cog_margin_m", "cp_from_datum_m",
        }
        # All values are None when source is missing
        assert all(v is None for v in out.values())

    def test_extract_cog_budget_returns_dict_when_mass_properties_populated(self):
        from analyses.types import MassPropertiesResult
        from process.export import _extract_cog_budget
        mp = MassPropertiesResult(
            cog_from_datum_m=0.3,
            cog_wet_from_datum_m=0.32,
            total_dry_mass_kg=6.0,
            total_wet_mass_kg=7.5,
        )
        mr = _make_mr_phase24(arch="free_flyer_inhouse", mp=mp)
        out = _extract_cog_budget(mr)
        assert out["cog_from_datum_m"] == 0.3
        assert out["cog_wet_from_datum_m"] == 0.32
        assert out["total_dry_mass_kg"] == 6.0
        assert out["total_wet_mass_kg"] == 7.5
        # D-06: cog_margin_m and cp_from_datum_m default None
        assert out["cog_margin_m"] is None
        assert out["cp_from_datum_m"] is None

    # ── _extract_thermal_budget ──

    def test_extract_thermal_budget_returns_dict_with_all_10_keys(self):
        from analyses.types import PayloadThermalBudgetResult
        from process.export import _extract_thermal_budget
        ptb = PayloadThermalBudgetResult(
            launch_T_min_K=283.0,
            launch_T_max_K=293.0,
            cruise_T_min_K=270.0,
            cruise_T_max_K=300.0,
            entry_bondline_T_K=440.0,
            descent_T_min_K=275.0,
            recovery_T_max_K=308.0,
            biology_req_min_K=274.0,
            biology_req_max_K=310.0,
            within_limits=True,
        )
        mr = _make_mr_phase24(arch="free_flyer_inhouse", ptb=ptb)
        out = _extract_thermal_budget(mr)
        assert set(out.keys()) == {
            "launch_T_min_K", "launch_T_max_K",
            "cruise_T_min_K", "cruise_T_max_K",
            "entry_bondline_T_K", "descent_T_min_K",
            "recovery_T_max_K", "biology_req_min_K",
            "biology_req_max_K", "within_limits",
        }
        assert out["recovery_T_max_K"] == 308.0
        assert out["within_limits"] is True

    def test_extract_thermal_budget_returns_dict_of_none_when_field_missing(self):
        from process.export import _extract_thermal_budget
        mr = _make_mr_phase24(arch="stage_ride", ptb=None)
        out = _extract_thermal_budget(mr)
        assert isinstance(out, dict)
        assert all(v is None for v in out.values())

    # ── _extract_pointing_budget ──

    def test_extract_pointing_budget_returns_dict_when_populated(self):
        from analyses.types import PointingBudgetResult
        from process.export import _extract_pointing_budget
        pb = PointingBudgetResult(
            pointing_accuracy_deg=0.5,
            pointing_requirement_deg=1.0,
            margin_deg=0.5,
            within_limits=True,
            method="gravity_gradient + reaction_wheel",
        )
        mr = _make_mr_phase24(arch="free_flyer_inhouse", pb=pb)
        out = _extract_pointing_budget(mr)
        assert out["pointing_accuracy_deg"] == 0.5
        assert out["pointing_requirement_deg"] == 1.0
        assert out["margin_deg"] == 0.5
        assert out["within_limits"] is True
        assert out["method"] == "gravity_gradient + reaction_wheel"

    def test_extract_pointing_budget_returns_dict_of_none_when_field_missing(self):
        from process.export import _extract_pointing_budget
        mr = _make_mr_phase24(arch="stage_ride", pb=None)
        out = _extract_pointing_budget(mr)
        assert isinstance(out, dict)
        assert all(v is None for v in out.values())

    # ── _extract_volume_budget ──

    def test_extract_volume_budget_stage_ride_is_host_constrained(self):
        from process.export import _extract_volume_budget
        # Stage_Ride: detection via architecture string (Pitfall 2 mitigation)
        mr = _make_mr_phase24(arch="stage_ride")
        concept_data = _make_concept_data_phase24(
            arch="stage_ride",
            payload_volume_m3=0.001,
            has_payload_bay_compat=False,
        )
        out = _extract_volume_budget(mr, concept_data)
        assert out["constraint_class"] == "host_constrained"
        assert out["payload_volume_m3"] == 0.001

    def test_extract_volume_budget_hosted_iod_is_host_constrained_via_arch_evidence(self):
        from process.export import _extract_volume_budget
        # Hosted_IOD: detection via arch_evidence.payload_bay_compatibility (D-14)
        mr = _make_mr_phase24(arch="hosted_cubelab_iod")
        concept_data = _make_concept_data_phase24(
            arch="hosted_cubelab_iod",
            payload_volume_m3=0.005,
            has_payload_bay_compat=True,
        )
        out = _extract_volume_budget(mr, concept_data)
        assert out["constraint_class"] == "host_constrained"
        assert out["payload_volume_m3"] == 0.005
        assert out["claim"] == "host bay constraint"
        assert out["evidence_quality"] == "PRELIMINARY"

    def test_extract_volume_budget_free_flyer_tug_is_bus_constrained(self):
        from process.export import _extract_volume_budget
        mr = _make_mr_phase24(arch="free_flyer_tug")
        concept_data = _make_concept_data_phase24(
            arch="free_flyer_tug",
            payload_volume_m3=0.002,
        )
        out = _extract_volume_budget(mr, concept_data)
        assert out["constraint_class"] == "bus_constrained"

    def test_extract_volume_budget_free_flyer_inhouse_is_design_variable(self):
        from process.export import _extract_volume_budget
        mr = _make_mr_phase24(arch="free_flyer_inhouse")
        concept_data = _make_concept_data_phase24(
            arch="free_flyer_inhouse",
            payload_volume_m3=0.002,
        )
        out = _extract_volume_budget(mr, concept_data)
        assert out["constraint_class"] == "design_variable"

    def test_extract_volume_budget_returns_default_when_concept_data_is_none(self):
        from process.export import _extract_volume_budget
        mr = _make_mr_phase24(arch="free_flyer_inhouse")
        out = _extract_volume_budget(mr, None)
        # Defensive default per plan: design_variable when no concept data
        assert isinstance(out, dict)
        assert out["constraint_class"] == "design_variable"
        assert out["payload_volume_m3"] is None

    # ── _build_architecture_budgets extension ──

    def test_build_architecture_budgets_includes_8_keys_per_architecture(self):
        from analyses.types import (
            MassPropertiesResult,
            PayloadThermalBudgetResult,
            PointingBudgetResult,
        )
        from process.export import _build_architecture_budgets
        mp = MassPropertiesResult(
            cog_from_datum_m=0.3,
            cog_wet_from_datum_m=0.32,
            total_dry_mass_kg=6.0,
            total_wet_mass_kg=7.5,
        )
        ptb = PayloadThermalBudgetResult(
            launch_T_min_K=283.0, launch_T_max_K=293.0,
            cruise_T_min_K=270.0, cruise_T_max_K=300.0,
            entry_bondline_T_K=440.0, descent_T_min_K=275.0,
            recovery_T_max_K=308.0, biology_req_min_K=274.0,
            biology_req_max_K=310.0, within_limits=True,
        )
        pb = PointingBudgetResult(
            pointing_accuracy_deg=0.5,
            pointing_requirement_deg=1.0,
            margin_deg=0.5,
            within_limits=True,
            method="gravity_gradient + reaction_wheel",
        )
        mr = _make_mr_phase24(arch="free_flyer_inhouse", mp=mp, ptb=ptb, pb=pb)
        concept_by_arch_name = {
            "free_flyer_inhouse": _make_concept_data_phase24(
                arch="free_flyer_inhouse",
                payload_volume_m3=0.002,
            ),
        }
        out = _build_architecture_budgets(
            {"free_flyer_inhouse": mr},
            concept_by_arch_name=concept_by_arch_name,
        )
        assert "free_flyer_inhouse" in out
        arch_dict = out["free_flyer_inhouse"]
        # 9 keys per architecture (4 existing + 4 Phase 24 + 1 entry_analysis)
        expected_keys = {
            "mass_budget", "power_budget", "link_budget", "conops_segments",
            "cog_budget", "thermal_budget", "pointing_budget", "volume_budget",
            "entry_analysis",
        }
        assert set(arch_dict.keys()) == expected_keys

    def test_build_architecture_budgets_safe_without_concept_data(self):
        from analyses.types import MassPropertiesResult
        from process.export import _build_architecture_budgets
        mp = MassPropertiesResult(
            cog_from_datum_m=0.3,
            cog_wet_from_datum_m=0.32,
            total_dry_mass_kg=6.0,
            total_wet_mass_kg=7.5,
        )
        mr = _make_mr_phase24(arch="free_flyer_inhouse", mp=mp)
        out = _build_architecture_budgets({"free_flyer_inhouse": mr})  # no kwarg
        arch_dict = out["free_flyer_inhouse"]
        # All 9 keys present even without concept data
        assert "volume_budget" in arch_dict
        # volume_budget defensively returns design_variable when no concept data
        vb = arch_dict["volume_budget"]
        assert isinstance(vb, dict)
        assert vb.get("constraint_class") == "design_variable"
        # The 7 other budgets still populate normally
        cog = arch_dict["cog_budget"]
        assert cog["cog_from_datum_m"] == 0.3
