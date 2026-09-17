"""Unit tests for knowledge/visibility.py compute_contact_windows (VIS-01 / Phase 14)."""
from __future__ import annotations

import json
import math
from typing import Any

from analyses.astrodynamics.visibility import compute_contact_windows

# ── Representative inputs ──────────────────────────────────────────────────
_REP_ORBIT_ALT_KM = 400.0
_REP_INC_DEG = 97.5
_SVALBARD: dict[str, Any] = {"name": "Svalbard (KSAT)", "lat_deg": 78.2, "lon_deg": 15.4, "min_elevation_deg": 5.0}
_ESOC: dict[str, Any] = {"name": "ESOC (Darmstadt)", "lat_deg": 49.87, "lon_deg": 8.62, "min_elevation_deg": 5.0}
_REP_STATIONS: list[dict[str, Any]] = [_SVALBARD, _ESOC]
_REP_PHASES: dict[str, Any] = {
    "deorbit":  {"start_s": -900, "end_s": 0},
    "entry":    {"start_s": 0,    "end_s": 210},
    "descent":  {"start_s": 210,  "end_s": 700},
}


def _run(stations: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return compute_contact_windows(
        _REP_ORBIT_ALT_KM,
        _REP_INC_DEG,
        stations or _REP_STATIONS,
        _REP_PHASES,
    )


class TestComputeContactWindows:
    def test_returns_dict_with_station_keys(self) -> None:
        r = _run()
        assert isinstance(r, dict)
        assert "Svalbard (KSAT)" in r
        assert "ESOC (Darmstadt)" in r

    def test_windows_have_start_end_s_and_phase(self) -> None:
        r = _run()
        for station_data in r.values():
            for w in station_data["windows"]:
                assert "start_s" in w
                assert "end_s" in w
                assert "phase" in w
                assert w["end_s"] >= w["start_s"]

    def test_total_contact_min_non_negative(self) -> None:
        r = _run()
        for station_data in r.values():
            assert station_data["total_contact_min"] >= 0.0

    def test_max_elevation_deg_range_0_to_90(self) -> None:
        r = _run()
        for station_data in r.values():
            if station_data["windows"]:
                assert 0.0 <= station_data["max_elevation_deg"] <= 90.0

    def test_blackout_intervals_when_corridor_absent(self) -> None:
        # Should return empty blackout_intervals gracefully (Risk 3)
        r = compute_contact_windows(
            _REP_ORBIT_ALT_KM, _REP_INC_DEG, _REP_STATIONS, _REP_PHASES,
            entry_corridor_path="outputs/nonexistent_corridor_test.json",
        )
        for station_data in r.values():
            assert station_data["blackout_intervals"] == []

    def test_explicit_blackout_intervals_override_corridor_file(self, tmp_path) -> None:
        """Pipeline-provided blackout data takes precedence over a stale file."""
        corridor_path = tmp_path / "entry_corridor.json"
        corridor_path.write_text(
            json.dumps(
                {
                    "stale": {
                        "sizing_trajectories": {
                            "nominal": {"time_s": [0.0, 1.0], "altitude_km": [80.0, 35.0]}
                        }
                    }
                }
            )
        )
        expected = [{"start_s": 12.5, "end_s": 23.5}]

        result = compute_contact_windows(
            _REP_ORBIT_ALT_KM,
            _REP_INC_DEG,
            _REP_STATIONS,
            _REP_PHASES,
            entry_corridor_path=str(corridor_path),
            blackout_intervals=expected,
        )

        for station_data in result.values():
            assert station_data["blackout_intervals"] == expected

    def test_polar_station_has_more_contacts_than_equatorial(self) -> None:
        equatorial = {"name": "Equatorial", "lat_deg": 0.0, "lon_deg": 0.0, "min_elevation_deg": 5.0}
        r = compute_contact_windows(_REP_ORBIT_ALT_KM, _REP_INC_DEG,
                                     [_SVALBARD, equatorial], _REP_PHASES)
        # High-latitude polar station gets more contacts per orbit from SSO
        svalbard_windows = len(r["Svalbard (KSAT)"]["windows"])
        equatorial_windows = len(r["Equatorial"]["windows"])
        assert svalbard_windows >= equatorial_windows  # Svalbard should be >= equatorial

    def test_no_windows_below_min_elevation(self) -> None:
        # min_elevation_deg=89.99 means only direct zenith passes would count;
        # use a station in polar orbit shadow zone where geometry prevents direct zenith
        # A cleaner test: verify total_contact_min == 0 for min_elevation_deg=91.0 (above maximum possible)
        impossible_station = {"name": "Test", "lat_deg": 0.0, "lon_deg": 180.0, "min_elevation_deg": 91.0}
        r = compute_contact_windows(_REP_ORBIT_ALT_KM, _REP_INC_DEG,
                                     [impossible_station], _REP_PHASES)
        assert r["Test"]["windows"] == []
        assert r["Test"]["total_contact_min"] == 0.0


class TestElevationFormula:
    def test_zenith_elevation_is_90_deg(self) -> None:
        from analyses.astrodynamics.visibility import _elevation_deg
        # rho=0 => spacecraft directly overhead => elevation = 90 deg
        el = _elevation_deg(0.0, 400.0)
        assert abs(el - 90.0) < 0.01

    def test_negative_elevation_below_horizon(self) -> None:
        from analyses.astrodynamics.visibility import _elevation_deg
        # rho larger than horizon angle => elevation < 0
        el = _elevation_deg(math.pi / 2.0, 400.0)  # 90 deg central angle
        assert el < 0.0

    def test_formula_matches_d04_spec(self) -> None:
        from analyses.astrodynamics.visibility import _elevation_deg
        # Horizon angle at 400 km: arccos(Re/(Re+h)) = arccos(6371/6771) ≈ 19.8 deg
        # At rho=10 deg (well within LOS) elevation should be positive
        el = _elevation_deg(math.radians(10.0), 400.0)
        assert el > 0.0
        # At rho=25 deg (beyond horizon ~19.8 deg) elevation should be negative
        el_beyond_horizon = _elevation_deg(math.radians(25.0), 400.0)
        assert el_beyond_horizon < 0.0
