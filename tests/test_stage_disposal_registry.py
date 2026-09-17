"""CO-01 regression tests: StageDisposalRide uses SupplyRegistry (Phase 19)."""
from __future__ import annotations

from pathlib import Path

import pytest


def _make_vehicle():  # type: ignore[return]
    from core.vehicle import Geometry, Payload, Vehicle
    return Vehicle(
        tag="stage_ride",
        geometry=Geometry(diameter_m=0.50, length_m=0.39, Cd=1.05),
        payload=Payload(
            mass_kg=10.0,
            volume_m3=0.001,
            biology_min_duration_days=5.0,
            temperature_limits_K=(274.0, 310.0),
        ),
    )


def _make_state():  # type: ignore[return]
    from core.state import MissionState, OrbitalState
    return MissionState(
        mass_kg=45.0,
        orbit=OrbitalState(alt_km=400.0, inclination_deg=97.5),
        power=None,
        time_elapsed_days=0.0,
    )


def _make_analyses():  # type: ignore[return]
    from analyses.base import AnalysisSet
    return AnalysisSet(
        trajectory=None, thermal=None, mass=None, orbital=None,
        power=None, comms=None, deorbit=None, cost=None,
        regulatory=None, insurance=None, operations=None, launch_integration=None,
    )


def test_stage_disposal_registry_none_raises() -> None:
    """CO-01: StageDisposalRide with registry=None raises RuntimeError mentioning SupplyRegistry."""
    from missions.segments.stage_disposal_ride import StageDisposalRide
    seg = StageDisposalRide(
        launch_vehicle_tag="rocketlab_electron",
        trajectory_class="LEO_Nominal",
        tps_material="PICA_family",
    )
    with pytest.raises(RuntimeError, match="SupplyRegistry"):
        seg.evaluate(_make_vehicle(), _make_state(), _make_analyses(), None)


def test_stage_disposal_registry_eip_alt(registry) -> None:  # type: ignore[no-untyped-def]
    """CO-01: StageDisposalRide with real registry returns eip_alt_km == 120.0."""
    from missions.segments.stage_disposal_ride import StageDisposalRide
    seg = StageDisposalRide(
        launch_vehicle_tag="rocketlab_electron",
        trajectory_class="LEO_Nominal",
        tps_material="PICA_family",
    )
    entry_data, _ = seg.evaluate(_make_vehicle(), _make_state(), _make_analyses(), registry)
    assert entry_data["eip_alt_km"] == pytest.approx(120.0)


def test_stage_disposal_registry_disposal_alt(registry) -> None:  # type: ignore[no-untyped-def]
    """CO-01: StageDisposalRide with real registry returns disposal_alt_km == 300.0."""
    from missions.segments.stage_disposal_ride import StageDisposalRide
    seg = StageDisposalRide(
        launch_vehicle_tag="rocketlab_electron",
        trajectory_class="LEO_Nominal",
        tps_material="PICA_family",
    )
    entry_data, _ = seg.evaluate(_make_vehicle(), _make_state(), _make_analyses(), registry)
    assert entry_data["disposal_alt_km"] == pytest.approx(300.0)


def test_stage_disposal_registry_fpa(registry) -> None:  # type: ignore[no-untyped-def]
    """CO-01: StageDisposalRide with real registry returns eip_fpa_deg == -1.5."""
    from missions.segments.stage_disposal_ride import StageDisposalRide
    seg = StageDisposalRide(
        launch_vehicle_tag="rocketlab_electron",
        trajectory_class="LEO_Nominal",
        tps_material="PICA_family",
    )
    entry_data, _ = seg.evaluate(_make_vehicle(), _make_state(), _make_analyses(), registry)
    assert entry_data["eip_fpa_deg"] == pytest.approx(-1.5)


def test_stage_disposal_shim_deleted() -> None:
    """CO-01: _load_launch_vehicle_catalogue function must not exist in stage_disposal_ride."""
    import missions.segments.stage_disposal_ride as m
    assert not hasattr(m, "_load_launch_vehicle_catalogue"), (
        "CO-01 incomplete: _load_launch_vehicle_catalogue shim still present"
    )


def test_stage_disposal_no_yaml_import() -> None:
    """CO-01: stage_disposal_ride.py must not import yaml after shim removal."""
    src = Path("missions/segments/stage_disposal_ride.py").read_text()
    assert "import yaml" not in src, (
        "CO-01 incomplete: stage_disposal_ride.py still imports yaml"
    )
