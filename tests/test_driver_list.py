"""P35.Bundle-A — Tests for load_driver_list() + Driver schema.

Six test classes:

  TestSchemaConstruction      Driver instantiation paths (CLOSED numeric,
                              categorical, catalogue-OPEN). XOR validators.
  TestSchemaValidation        extra=forbid, applies_to validation,
                              gate_threshold/units joint specification.
  TestProductionCatalogue     Load production checklist.yaml; assert
                              against the 15-driver evo §10.8 coverage set.
  TestPerDriverInvariants     Sweep production drivers; assert each entry
                              has non-empty title, valid group/track,
                              valid applies_to architectures.
  TestLoaderBehaviour         lru_cache, custom path override, malformed
                              YAML rejection.
  TestApplicabilityCorrectness Spot-check that derived applies_to matches
                              the _NA_RULES rules from arch_select.py.

Companion to:
  - docs/reference/archive/implementation_plan.md §5 / Phase 35
  - docs/reference/archive/EXECUTION.md P35.Bundle-A
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from analyses.regulatory.driver_list import (
    Driver,
    clear_driver_list_cache,
    load_driver_list,
)


# All 16 drivers per docs/reference/archive/evolution_plan.md §10.8 / DCT view.
# Count: 15 → 16 at P48 closer (daily_downlink_sufficiency added to
# COMMS group; closure_predicate link_margin_reliability_p_ge_0
# dispatches via app.domain.comms.compute_link_margin_distribution).
_EXPECTED_DRIVER_IDS: frozenset[str] = frozenset({
    # MISSION (3)
    "biology_minimum", "sample_return", "mission_orbit_alt",
    # ENTRY_TPS (4)
    "eip_constrained_by_stage", "peak_decel", "tps_mass_fraction",
    "entry_corridor_width",
    # REGULATORY (4)
    "operator_licence", "ofcom_filing", "caa_reentry_approval",
    "regulatory_critical_path",
    # INSURANCE (2)
    "third_party_liability", "expected_casualties",
    # PROGRAMMATIC (2)
    "ops_fte", "programme_cost",
    # COMMS (1) — added at P48 closer
    "daily_downlink_sufficiency",
})


_EXPECTED_GROUP_COUNTS: dict[str, int] = {
    "MISSION": 3,
    "ENTRY_TPS": 4,
    "REGULATORY": 4,
    "INSURANCE": 2,
    "PROGRAMMATIC": 2,
    "COMMS": 1,
}


# ── Schema-construction tests ─────────────────────────────────────────


class TestSchemaConstruction:
    """Cover the three valid Driver shapes plus invalid constructions."""

    def test_closed_numeric_driver(self) -> None:
        """Standard numeric driver with both threshold + units set."""
        d = Driver(
            id="biology_minimum",
            group="MISSION",
            track="mission",
            title="Biology Minimum",
            applies_to_architectures=["hosted_cubelab_iod", "free_flyer_inhouse"],
            closure_predicate="biology_duration_days_achieved",
            gate_threshold=28.0,
            gate_units="days",
            gate_text="≥28 days",
        )
        assert d.gate_threshold == 28.0
        assert d.gate_units == "days"
        assert d.pending is None

    def test_categorical_driver_no_threshold(self) -> None:
        """Regulatory-style driver with no numeric threshold (categorical)."""
        d = Driver(
            id="operator_licence",
            group="REGULATORY",
            track="safety",
            title="Operator Licence",
            applies_to_architectures=["stage_ride"],
            gate_text="filed or not required",
        )
        assert d.gate_threshold is None
        assert d.gate_units is None
        assert d.pending is None

    def test_catalogue_open_driver(self) -> None:
        """Catalogue-OPEN driver: threshold + units null, pending set."""
        d = Driver(
            id="third_party_liability",
            group="INSURANCE",
            track="safety",
            title="3rd Party Liability",
            applies_to_architectures=["stage_ride"],
            gate_text="TBD",
            pending="Confirm minimum coverage from insurance market",
        )
        assert d.gate_threshold is None
        assert d.pending is not None
        assert "coverage" in d.pending


# ── Schema-validation tests ───────────────────────────────────────────


class TestSchemaValidation:
    """Driver-level invariants enforced by the Pydantic model."""

    def test_extra_field_rejected(self) -> None:
        """ConfigDict(extra='forbid') catches typos at load time."""
        with pytest.raises(Exception, match="extra"):
            Driver(
                id="biology_minimum",
                group="MISSION",
                track="mission",
                title="Biology Minimum",
                applies_to_architectures=["hosted_cubelab_iod"],
                gate_text="≥28 days",
                unknown_field="oops",  # type: ignore[call-arg]
            )

    def test_unknown_architecture_rejected(self) -> None:
        """applies_to_architectures entries must be in the canonical 5-arch set."""
        with pytest.raises(Exception, match="unknown architectures"):
            Driver(
                id="biology_minimum",
                group="MISSION",
                track="mission",
                title="Biology Minimum",
                applies_to_architectures=["NOT_A_REAL_ARCH"],
                gate_text="≥28 days",
            )

    def test_invalid_group_rejected(self) -> None:
        """Literal[...] enforces the 5-group set."""
        with pytest.raises(Exception):
            Driver(
                id="biology_minimum",
                group="FAKE_GROUP",  # type: ignore[arg-type]
                track="mission",
                title="Biology Minimum",
                applies_to_architectures=["hosted_cubelab_iod"],
                gate_text="≥28 days",
            )

    def test_invalid_track_rejected(self) -> None:
        with pytest.raises(Exception):
            Driver(
                id="biology_minimum",
                group="MISSION",
                track="FAKE_TRACK",  # type: ignore[arg-type]
                title="Biology Minimum",
                applies_to_architectures=["hosted_cubelab_iod"],
                gate_text="≥28 days",
            )

    def test_gate_threshold_without_units_rejected(self) -> None:
        """gate_threshold without gate_units rejected — number needs units
        to be meaningful."""
        with pytest.raises(Exception, match="units to be meaningful"):
            Driver(
                id="biology_minimum",
                group="MISSION",
                track="mission",
                title="Biology Minimum",
                applies_to_architectures=["hosted_cubelab_iod"],
                gate_threshold=28.0,  # set
                gate_units=None,      # but units null — invalid
                gate_text="≥28 days",
            )

    def test_gate_units_without_threshold_accepted(self) -> None:
        """gate_units without gate_threshold IS valid — covers range gates
        (e.g. mission_orbit_alt: 400-550 km) and descriptive gates where
        units anchor the gate_text without a single numeric threshold."""
        d = Driver(
            id="mission_orbit_alt",
            group="MISSION",
            track="mission",
            title="Mission Orbit Alt",
            applies_to_architectures=["hosted_cubelab_iod"],
            gate_threshold=None,
            gate_units="km",
            gate_text="400–550 km operational",
        )
        assert d.gate_threshold is None
        assert d.gate_units == "km"

    def test_empty_applies_to_rejected(self) -> None:
        """min_length=1 on applies_to_architectures."""
        with pytest.raises(Exception):
            Driver(
                id="biology_minimum",
                group="MISSION",
                track="mission",
                title="Biology Minimum",
                applies_to_architectures=[],
                gate_text="≥28 days",
            )


# ── Production-catalogue tests ────────────────────────────────────────


class TestProductionCatalogue:
    """Load the production checklist.yaml; assert 15-driver coverage."""

    @pytest.fixture(autouse=True)
    def _clear_cache(self) -> None:
        clear_driver_list_cache()

    def test_loads_exactly_fifteen_drivers(self) -> None:
        drivers = load_driver_list()
        assert len(drivers) == 16, (
            f"expected 16 drivers per evo §10.8 (15 + 1 COMMS added at P48 "
            f"closer), got {len(drivers)}"
        )

    def test_driver_ids_match_evo_10_8(self) -> None:
        drivers = load_driver_list()
        ids = {d.id for d in drivers}
        missing = _EXPECTED_DRIVER_IDS - ids
        extra = ids - _EXPECTED_DRIVER_IDS
        assert not missing, f"checklist.yaml missing drivers: {sorted(missing)}"
        assert not extra, f"checklist.yaml has unexpected drivers: {sorted(extra)}"

    def test_group_counts_match_evo_10_8(self) -> None:
        drivers = load_driver_list()
        from collections import Counter
        # Counter[DriverGroup] doesn't accept `str` keys at the type-checker
        # layer; .get() accepts arbitrary keys and returns the default for
        # missing — equivalent runtime behaviour, clean static typing.
        counts: Counter[str] = Counter(str(d.group) for d in drivers)
        for group, expected in _EXPECTED_GROUP_COUNTS.items():
            actual = counts.get(group, 0)
            assert actual == expected, (
                f"group {group!r}: expected {expected} drivers, got {actual}"
            )

    def test_all_drivers_have_non_empty_titles(self) -> None:
        for d in load_driver_list():
            assert d.title, f"driver {d.id} has empty title"

    def test_each_driver_has_gate_text(self) -> None:
        """gate_text is always populated (required by schema, but check
        production catalogue too)."""
        for d in load_driver_list():
            assert d.gate_text, f"driver {d.id} has empty gate_text"


# ── Per-driver invariants on the production catalogue ─────────────────


class TestPerDriverInvariants:

    @pytest.fixture(autouse=True)
    def _clear_cache(self) -> None:
        clear_driver_list_cache()

    def test_numeric_drivers_have_units(self) -> None:
        """gate_threshold + gate_units joint specification confirmed at
        the production-catalogue layer."""
        for d in load_driver_list():
            if d.gate_threshold is not None:
                assert d.gate_units, (
                    f"driver {d.id} has gate_threshold={d.gate_threshold} "
                    f"but null gate_units"
                )

    # NOTE: an earlier draft asserted "categorical drivers have no units",
    # but the loosened validator allows gate_units without gate_threshold
    # to cover range gates (mission_orbit_alt: 400–550 km). The original
    # invariant no longer holds; the schema validator catches the only
    # meaningful constraint (threshold-without-units is rejected at
    # construction). No production-data invariant to test here.

    def test_pending_only_when_threshold_null(self) -> None:
        """pending is the catalogue-OPEN marker; only valid when threshold null."""
        for d in load_driver_list():
            if d.pending is not None:
                assert d.gate_threshold is None, (
                    f"driver {d.id} has pending set but gate_threshold non-null"
                )

    def test_physics_drivers_have_closure_predicate(self) -> None:
        """Physics drivers (MISSION + ENTRY_TPS + Ec) reference a physics
        output key via closure_predicate."""
        # From process/arch_select.py PHYSICS_DRIVERS:
        physics_set = {
            "biology_minimum", "peak_decel", "tps_mass_fraction",
            "entry_corridor_width", "expected_casualties",
            "mission_orbit_alt",
        }
        # eip_constrained_by_stage is in PHYSICS_DRIVERS but is structural
        # (boolean-derived from architecture metadata), not a numerical
        # physics output — its closure_predicate is null by design.
        for d in load_driver_list():
            if d.id in physics_set:
                assert d.closure_predicate is not None, (
                    f"physics driver {d.id} should reference a physics-"
                    f"output-key via closure_predicate; got None"
                )


# ── Loader-behaviour tests ────────────────────────────────────────────


class TestLoaderBehaviour:
    """lru_cache, custom-path override, malformed-YAML handling."""

    def test_loader_returns_fresh_list_per_call(self) -> None:
        """Returned list is mutable per call; cache holds an immutable tuple."""
        clear_driver_list_cache()
        a = load_driver_list()
        b = load_driver_list()
        assert a == b
        assert a is not b  # different list objects — cache returns fresh per call
        # Mutate `a` by popping the last entry; confirm `b` and a fresh call
        # are unaffected (i.e. cache holds an immutable tuple, not the list).
        original_len = len(a)
        a.pop()
        assert len(a) == original_len - 1
        assert len(b) == original_len  # `b` unchanged by `a`'s mutation
        c = load_driver_list()
        assert len(c) == original_len  # fresh call returns full list again

    def test_custom_path_override(self, tmp_path: Path) -> None:
        """Tests can inject a synthetic checklist via path argument."""
        synthetic = tmp_path / "synthetic_checklist.yaml"
        synthetic.write_text(yaml.safe_dump({
            "drivers": [
                {
                    "id": "synthetic_driver",
                    "group": "MISSION",
                    "track": "mission",
                    "title": "Synthetic Driver",
                    "applies_to_architectures": ["stage_ride"],
                    "closure_predicate": None,
                    "gate_threshold": None,
                    "gate_units": None,
                    "gate_text": "test gate",
                    "pending": None,
                }
            ],
            # checklist.yaml normally also has architectures: but the
            # driver_list loader only reads drivers:
        }))
        clear_driver_list_cache()
        drivers = load_driver_list(synthetic)
        assert len(drivers) == 1
        assert drivers[0].id == "synthetic_driver"

    def test_missing_drivers_section_rejected(self, tmp_path: Path) -> None:
        synthetic = tmp_path / "no_drivers.yaml"
        synthetic.write_text(yaml.safe_dump({"architectures": []}))
        clear_driver_list_cache()
        with pytest.raises(ValueError, match="missing the 'drivers:' section"):
            load_driver_list(synthetic)

    def test_drivers_section_must_be_list(self, tmp_path: Path) -> None:
        synthetic = tmp_path / "bad_drivers.yaml"
        synthetic.write_text(yaml.safe_dump({"drivers": "not_a_list"}))
        clear_driver_list_cache()
        with pytest.raises(ValueError, match="must be a list"):
            load_driver_list(synthetic)


# ── Applicability correctness (vs _NA_RULES) ──────────────────────────


class TestApplicabilityCorrectness:
    """Spot-check that applies_to_architectures matches _NA_RULES in
    arch_select.py. These are the most regulatorily-defensible
    assertions: each exclusion has a documented reason in _NA_RULES.
    """

    @pytest.fixture(autouse=True)
    def _clear_cache(self) -> None:
        clear_driver_list_cache()

    def _by_id(self, drivers: list[Driver], id_: str) -> Driver:
        return next(d for d in drivers if d.id == id_)

    def test_biology_minimum_excludes_stage_ride(self) -> None:
        """Stage_Ride INFEASIBLE for biology_minimum (PRD §Part 5)."""
        d = self._by_id(load_driver_list(), "biology_minimum")
        assert "stage_ride" not in d.applies_to_architectures

    def test_sample_return_excludes_stage_ride(self) -> None:
        """Stage_Ride INFEASIBLE for sample_return (no recovery)."""
        d = self._by_id(load_driver_list(), "sample_return")
        assert "stage_ride" not in d.applies_to_architectures

    def test_expected_casualties_excludes_no_recovery_archs(self) -> None:
        """Ec only meaningful where there IS a controlled re-entry."""
        d = self._by_id(load_driver_list(), "expected_casualties")
        assert "stage_ride" not in d.applies_to_architectures
        assert "hosted_cubelab_iod" not in d.applies_to_architectures
        assert "free_flyer_tug" in d.applies_to_architectures
        assert "free_flyer_bus" in d.applies_to_architectures
        assert "free_flyer_inhouse" in d.applies_to_architectures

    def test_hosted_iod_natural_decay_exclusions(self) -> None:
        """Hosted_IOD has no controlled entry / no TPS — these don't apply."""
        for driver_id in (
            "peak_decel", "tps_mass_fraction", "entry_corridor_width",
            "eip_constrained_by_stage",
        ):
            d = self._by_id(load_driver_list(), driver_id)
            assert "hosted_cubelab_iod" not in d.applies_to_architectures, (
                f"hosted_cubelab_iod should not apply to {driver_id} "
                f"(natural decay; no controlled entry)"
            )

    def test_regulatory_drivers_apply_to_all_five(self) -> None:
        """Regulatory drivers all apply to all 5 architectures (different
        lead times per checklist.yaml architectures: block)."""
        for driver_id in (
            "operator_licence", "ofcom_filing", "caa_reentry_approval",
            "regulatory_critical_path",
        ):
            d = self._by_id(load_driver_list(), driver_id)
            assert len(d.applies_to_architectures) == 5, (
                f"regulatory driver {driver_id} should apply to all 5 "
                f"architectures; got {len(d.applies_to_architectures)}"
            )
