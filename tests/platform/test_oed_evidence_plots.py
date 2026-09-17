"""P5/P6 server-rendered figures: absence must render as absence, and only as absence.

The open-geometry path is asserted against the selected scenario in
`test_hosted_controlled_recovery.py`. What matters here is the *pair*: a figure
that annotates a missing recovery package must stop doing so once one is
supplied, and must never substitute a surrogate boundary for a declared one.
"""

from __future__ import annotations

import pytest

from analyses.astrodynamics.oed_descent import propagate_geographic_descent
from process.platform.api.plots import (
    build_coupled_dispersion_plot,
    build_corridor_overlap_plot,
    build_geographic_descent_plot,
)
from tests.test_oed_descent import _request, _synthetic_area


def _descent_values(*, recovery_area: object | None = None) -> dict:
    population = propagate_geographic_descent(
        _request(recovery_area=recovery_area)  # type: ignore[arg-type]
    )
    return population.model_dump(mode="json")


def _annotation_text(figure: dict) -> str:
    return " ".join(item["text"] for item in figure["layout"].get("annotations", []))


def test_open_recovery_geometry_draws_no_polygon_and_states_the_absence() -> None:
    payload = build_geographic_descent_plot(descent_values=_descent_values(), concept="test")

    assert payload.plot_id == "mission.geographic_descent"
    # The touchdown cloud, and nothing else. No surrogate boundary.
    assert len(payload.figure["data"]) == 1
    assert payload.figure["data"][0]["name"] == "Touchdown locations"
    assert "declared OPEN" in _annotation_text(payload.figure)
    assert any("No recovery polygon is drawn" in note for note in payload.notes)


def test_supplied_recovery_geometry_draws_it_and_drops_the_absence_annotation() -> None:
    payload = build_geographic_descent_plot(
        descent_values=_descent_values(recovery_area=_synthetic_area()),
        concept="test",
    )

    names = [trace["name"] for trace in payload.figure["data"]]
    assert "Touchdown locations" in names
    assert any(name.startswith("Permitted area") for name in names)
    assert "Recovery target" in names
    # The absence annotation must clear once geometry exists, or it is decoration.
    assert "declared OPEN" not in _annotation_text(payload.figure)
    assert not any("No recovery polygon is drawn" in note for note in payload.notes)
    assert any("synthetic-square" in note for note in payload.notes)


def test_descent_plot_refuses_a_population_with_no_touchdown_locations() -> None:
    values = _descent_values()
    values["samples"] = [
        {**sample, "touchdown_latitude_deg": None, "touchdown_longitude_deg": None}
        for sample in values["samples"]
    ]

    with pytest.raises(ValueError, match="no touchdown locations"):
        build_geographic_descent_plot(descent_values=values, concept="test")


def test_corridor_overlap_plot_keeps_required_and_declared_corridors_when_they_conflict() -> None:
    values = _descent_values(recovery_area=_synthetic_area())
    entry_values = {
        "eip_corridor_intercept_comparison": {
            "eip_corridor": {
                "minimum_latitude_deg": 20.0,
                "maximum_latitude_deg": 30.0,
                "central_longitude_deg": 0.0,
                "longitude_half_width_deg": 10.0,
            }
        }
    }

    payload = build_corridor_overlap_plot(
        descent_values=values,
        entry_values=entry_values,
        concept="test",
    )

    assert payload.plot_id == "mission.corridor_overlap"
    names = [trace["name"] for trace in payload.figure["data"]]
    assert names == ["Required recovery-linked EIP envelope", "Declared P3 EIP corridor"]
    assert "NO OVERLAP" in _annotation_text(payload.figure)


def test_corridor_overlap_plot_is_withdrawn_when_recovery_geometry_is_open() -> None:
    with pytest.raises(ValueError, match="not derived"):
        build_corridor_overlap_plot(
            descent_values=_descent_values(),
            entry_values={"eip_corridor_intercept_comparison": {"eip_corridor": {}}},
            concept="test",
        )


def _dispersion_values(offsets: list[tuple[float, float]]) -> dict:
    return {
        "mode": "architecture_envelope_screening",
        "samples": [
            {
                "sample_id": f"draw-{index:03d}",
                "footprint_offset_north_m": north,
                "footprint_offset_east_m": east,
            }
            for index, (north, east) in enumerate(offsets)
        ],
    }


def test_dispersion_plot_projects_offsets_in_km_around_the_parent_nominal() -> None:
    payload = build_coupled_dispersion_plot(
        dispersion_values=_dispersion_values([(8_700.0, 2_400.0), (-8_700.0, -2_400.0)]),
        concept="test",
    )

    traces = {trace["name"]: trace for trace in payload.figure["data"]}
    offsets = next(trace for name, trace in traces.items() if name.startswith("Footprint"))
    # Metres in the record, kilometres on the axis.
    assert offsets["y"] == [8.7, -8.7]
    assert offsets["x"] == [2.4, -2.4]
    assert any("ellipse" in name for name in traces)
    assert traces["Parent nominal"]["x"] == [0.0]
    assert traces["Parent nominal"]["y"] == [0.0]


def test_dispersion_ellipse_is_centred_on_the_sample_mean_not_the_origin() -> None:
    """np.cov is taken about the sample mean, so the contour belongs there.

    Drawing it about the origin displaced the labelled 1-sigma ellipse by the
    population's mean offset. The parent nominal stays a separate marker at the
    origin, which is what the origin actually means here.
    """
    # Mean offset is deliberately non-zero: +2 km north, -1 km east.
    offsets = [(4_000.0, -3_000.0), (1_000.0, 1_000.0), (1_000.0, -1_000.0)]
    payload = build_coupled_dispersion_plot(
        dispersion_values=_dispersion_values(offsets), concept="test"
    )

    traces = {trace["name"]: trace for trace in payload.figure["data"]}
    ellipse = next(trace for name, trace in traces.items() if "ellipse" in name)
    # Midpoint of the extremes, not the mean of the sampled points: the polyline
    # closes on a duplicated vertex, which biases a plain average toward it.
    centre_x = (min(ellipse["x"]) + max(ellipse["x"])) / 2
    centre_y = (min(ellipse["y"]) + max(ellipse["y"])) / 2

    assert centre_y == pytest.approx(2.0, abs=1e-9)
    assert centre_x == pytest.approx(-1.0, abs=1e-9)
    # The bug this pins: a centre at the origin means the ellipse was drawn about
    # (0, 0) while its covariance was taken about the mean.
    assert centre_y != pytest.approx(0.0, abs=1e-6)

    assert traces["Parent nominal"]["x"] == [0.0]
    assert traces["Parent nominal"]["y"] == [0.0]
    assert traces["Sample mean"]["y"] == [pytest.approx(2.0)]
    assert traces["Sample mean"]["x"] == [pytest.approx(-1.0)]
    assert any("2.00 km north and 1.00 km west" in note for note in payload.notes)


def test_dispersion_plot_omits_the_ellipse_when_a_covariance_is_undefined() -> None:
    # One draw has no covariance. Drawing a degenerate ellipse would assert a
    # dispersion the evidence does not contain.
    payload = build_coupled_dispersion_plot(
        dispersion_values=_dispersion_values([(1_000.0, 500.0)]),
        concept="test",
    )

    names = [trace["name"] for trace in payload.figure["data"]]
    assert not any("ellipse" in name for name in names)
    assert any("at least two retained draws" in note for note in payload.notes)


def test_dispersion_plot_ignores_samples_that_never_reached_the_surface() -> None:
    values = _dispersion_values([(1_000.0, 500.0), (-1_000.0, -500.0)])
    values["samples"].append(
        {
            "sample_id": "draw-skipped",
            "footprint_offset_north_m": None,
            "footprint_offset_east_m": None,
        }
    )

    payload = build_coupled_dispersion_plot(dispersion_values=values, concept="test")

    assert len(payload.figure["data"][0]["x"]) == 2
    assert any("2 stored P6 footprint offsets" in note for note in payload.notes)
