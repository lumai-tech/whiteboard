"""P32.T2 — Tests for load_uncertainty_models() and DispersionsConfig.legacy_flat().

Coverage:
  1.  Old-format YAML (pre-T3) → legacy_flat() exact match to Phase 13 values
  2.  New-format YAML (post-T3) → legacy_flat() with typed provenance
  3.  legacy_flat() omits pending (value=None) entries silently
  4.  lru_cache: same object on repeated calls; different path → different object
  5.  FileNotFoundError on missing path
  6.  ValidationError on unknown YAML section field
  7.  XOR rule: value=None + no pending → ValidationError
  8.  XOR rule: value set + pending set → ValidationError
  9.  extra="forbid" on DispersionEntry (unknown field rejected)
  10. extra="forbid" on DispersionsConfig (unknown section rejected)
  11. Public re-export from analyses package (import path check)
  12. New-format partial YAML (not all 6 legacy keys) — only present keys in flat
  13. New-format with pending entry in one section — that key absent from flat
  14. Distribution types (all four valid values accepted)
  15. Empty new-format YAML (all sections empty) → legacy_flat() returns {}
"""
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from analyses._uncertainty_models_loader import (
    DispersionEntry,
    DispersionsConfig,
    _LEGACY_PROJECTION,
    _from_legacy_flat,
    load_uncertainty_models,
)


# ── Helpers ───────────────────────────────────────────────────────────


def _write_yaml(tmp_path: Path, content: str) -> Path:
    """Write a YAML string to a temp file and return the Path."""
    p = tmp_path / "uncertainty_models.yaml"
    p.write_text(textwrap.dedent(content), encoding="utf-8")
    return p


# Old-format YAML fixture — matches data/uncertainty_models.yaml Phase 13 baseline.
_OLD_FORMAT_YAML = """\
    uncertainty_models:
      default:
        eip_fpa_sigma_deg: 0.3
        eip_velocity_sigma_ms: 50.0
        eip_altitude_sigma_km: 2.0
        mass_sigma_pct: 3.0
        cd_sigma_pct: 5.0
        density_sigma_pct: 15.0
    """

# New-format YAML fixture — minimal sectioned format (post-T3 shape).
_NEW_FORMAT_YAML = """\
    uncertainty_models:
      eip:
        fpa:
          value: 0.35
          units: deg
          source: Heritage CubeLab MK-II flight reconstruction
          rationale: EIP FPA dispersion from prior flight data. Phase 13 baseline.
        velocity:
          value: 55.0
          units: m/s
          source: Heritage data
          rationale: Velocity sigma at EIP from prior mission.
        altitude:
          value: 2.5
          units: km
          source: Navigation analysis
          rationale: GPS-derived altitude uncertainty at EIP.
      aerodynamic:
        cd:
          value: 6.0
          units: '%'
          source: Wind tunnel + CFD
          rationale: Attitude-averaged Cd dispersion from tumble analysis.
      atmospheric:
        density:
          value: 15.0
          units: '%'
          source: NRLMSISE-00
          rationale: Standard atmospheric density model error band.
      mass_properties:
        mass:
          value: 3.0
          units: '%'
          source: System mass budget
          rationale: CBE with growth allowance per ECSS mass policy.
    """


# ── Old-format tests ──────────────────────────────────────────────────


class TestOldFormatLoading:
    """Load from the pre-T3 flat ``uncertainty_models.default`` YAML."""

    def test_returns_dispersions_config(self, tmp_path: Path) -> None:
        p = _write_yaml(tmp_path, _OLD_FORMAT_YAML)
        load_uncertainty_models.cache_clear()
        cfg = load_uncertainty_models(p)
        assert isinstance(cfg, DispersionsConfig)

    def test_legacy_flat_all_six_keys_present(self, tmp_path: Path) -> None:
        p = _write_yaml(tmp_path, _OLD_FORMAT_YAML)
        load_uncertainty_models.cache_clear()
        flat = load_uncertainty_models(p).legacy_flat()
        assert set(flat.keys()) == set(_LEGACY_PROJECTION.keys())

    def test_legacy_flat_phase13_values_exact(self, tmp_path: Path) -> None:
        """Round-trip: legacy_flat() reproduces the exact Phase 13 defaults."""
        p = _write_yaml(tmp_path, _OLD_FORMAT_YAML)
        load_uncertainty_models.cache_clear()
        flat = load_uncertainty_models(p).legacy_flat()
        assert flat["eip_fpa_sigma_deg"] == 0.3
        assert flat["eip_velocity_sigma_ms"] == 50.0
        assert flat["eip_altitude_sigma_km"] == 2.0
        assert flat["mass_sigma_pct"] == 3.0
        assert flat["cd_sigma_pct"] == 5.0
        assert flat["density_sigma_pct"] == 15.0

    def test_eip_section_populated(self, tmp_path: Path) -> None:
        p = _write_yaml(tmp_path, _OLD_FORMAT_YAML)
        load_uncertainty_models.cache_clear()
        cfg = load_uncertainty_models(p)
        assert "fpa" in cfg.eip
        assert "velocity" in cfg.eip
        assert "altitude" in cfg.eip

    def test_typed_entry_value(self, tmp_path: Path) -> None:
        p = _write_yaml(tmp_path, _OLD_FORMAT_YAML)
        load_uncertainty_models.cache_clear()
        cfg = load_uncertainty_models(p)
        assert cfg.eip["fpa"].value == pytest.approx(0.3)
        assert cfg.eip["fpa"].units == "deg"

    def test_new_sections_empty_in_old_format(self, tmp_path: Path) -> None:
        """power / thermal / link_budget / cost are empty from old format."""
        p = _write_yaml(tmp_path, _OLD_FORMAT_YAML)
        load_uncertainty_models.cache_clear()
        cfg = load_uncertainty_models(p)
        assert cfg.power == {}
        assert cfg.thermal == {}
        assert cfg.link_budget == {}
        assert cfg.cost == {}


# ── New-format tests ──────────────────────────────────────────────────


class TestNewFormatLoading:
    """Load from the post-T3 sectioned YAML."""

    def test_returns_dispersions_config(self, tmp_path: Path) -> None:
        p = _write_yaml(tmp_path, _NEW_FORMAT_YAML)
        load_uncertainty_models.cache_clear()
        cfg = load_uncertainty_models(p)
        assert isinstance(cfg, DispersionsConfig)

    def test_legacy_flat_new_format_values(self, tmp_path: Path) -> None:
        p = _write_yaml(tmp_path, _NEW_FORMAT_YAML)
        load_uncertainty_models.cache_clear()
        flat = load_uncertainty_models(p).legacy_flat()
        assert flat["eip_fpa_sigma_deg"] == pytest.approx(0.35)
        assert flat["eip_velocity_sigma_ms"] == pytest.approx(55.0)
        assert flat["eip_altitude_sigma_km"] == pytest.approx(2.5)
        assert flat["mass_sigma_pct"] == pytest.approx(3.0)
        assert flat["cd_sigma_pct"] == pytest.approx(6.0)
        assert flat["density_sigma_pct"] == pytest.approx(15.0)

    def test_provenance_fields_accessible(self, tmp_path: Path) -> None:
        p = _write_yaml(tmp_path, _NEW_FORMAT_YAML)
        load_uncertainty_models.cache_clear()
        cfg = load_uncertainty_models(p)
        fpa = cfg.eip["fpa"]
        assert "CubeLab" in fpa.source
        assert len(fpa.rationale) > 10

    def test_distribution_type_default_gaussian(self, tmp_path: Path) -> None:
        p = _write_yaml(tmp_path, _NEW_FORMAT_YAML)
        load_uncertainty_models.cache_clear()
        cfg = load_uncertainty_models(p)
        assert cfg.eip["fpa"].distribution_type == "gaussian"

    def test_partial_new_format_only_present_keys_in_flat(
        self, tmp_path: Path
    ) -> None:
        """Partial YAML (only eip section) → only eip keys in legacy_flat()."""
        yaml_content = """\
            uncertainty_models:
              eip:
                fpa:
                  value: 0.3
                  units: deg
                  source: test
                  rationale: test rationale here.
            """
        p = _write_yaml(tmp_path, yaml_content)
        load_uncertainty_models.cache_clear()
        flat = load_uncertainty_models(p).legacy_flat()
        assert set(flat.keys()) == {"eip_fpa_sigma_deg"}
        assert flat["eip_fpa_sigma_deg"] == pytest.approx(0.3)

    def test_empty_new_format_legacy_flat_empty(self, tmp_path: Path) -> None:
        """All sections empty → legacy_flat() returns {}."""
        yaml_content = "uncertainty_models: {}\n"
        p = _write_yaml(tmp_path, yaml_content)
        load_uncertainty_models.cache_clear()
        cfg = load_uncertainty_models(p)
        assert cfg.legacy_flat() == {}


# ── Pending / catalogue-OPEN tests ───────────────────────────────────


class TestPendingEntries:
    """legacy_flat() omits pending entries; XOR rules enforced."""

    def test_pending_entry_omitted_from_flat(self) -> None:
        """A catalogue-OPEN entry (value=None) must not appear in legacy_flat()."""
        cfg = DispersionsConfig(
            eip={
                "fpa": DispersionEntry(
                    value=None,
                    units="deg",
                    source="pending",
                    rationale="EIP FPA pending navigation finalisation.",
                    pending="Navigation PDR Q4 2026",
                )
            }
        )
        flat = cfg.legacy_flat()
        assert "eip_fpa_sigma_deg" not in flat

    def test_pending_entry_new_format_yaml(self, tmp_path: Path) -> None:
        """Pending entry in YAML → key absent from legacy_flat()."""
        yaml_content = """\
            uncertainty_models:
              eip:
                fpa:
                  value: null
                  units: deg
                  source: pending
                  rationale: Pending navigation finalisation.
                  pending: Navigation PDR Q4 2026
            """
        p = _write_yaml(tmp_path, yaml_content)
        load_uncertainty_models.cache_clear()
        cfg = load_uncertainty_models(p)
        flat = cfg.legacy_flat()
        assert "eip_fpa_sigma_deg" not in flat

    def test_xor_both_none_raises(self) -> None:
        """value=None with no pending → ValidationError."""
        import pydantic
        with pytest.raises(pydantic.ValidationError, match="closing action"):
            DispersionEntry(
                value=None,
                units="deg",
                source="x",
                rationale="y",
            )

    def test_xor_both_set_raises(self) -> None:
        """value set AND pending set → ValidationError."""
        import pydantic
        with pytest.raises(pydantic.ValidationError, match="catalogue-OPEN"):
            DispersionEntry(
                value=0.3,
                units="deg",
                source="x",
                rationale="y",
                pending="stale pending annotation",
            )


# ── Validation / schema guard tests ──────────────────────────────────


class TestSchemaValidation:
    """extra=forbid and Pydantic validation guards."""

    def test_unknown_entry_field_rejected(self) -> None:
        """extra=forbid on DispersionEntry rejects unknown fields."""
        import pydantic
        with pytest.raises(pydantic.ValidationError):
            DispersionEntry(
                value=0.3,
                units="deg",
                source="x",
                rationale="y",
                unknown_field="bad",  # type: ignore[call-arg]
            )

    def test_unknown_section_rejected(self) -> None:
        """extra=forbid on DispersionsConfig rejects unknown top-level sections."""
        import pydantic
        with pytest.raises(pydantic.ValidationError):
            DispersionsConfig(unknown_section={})  # type: ignore[call-arg]

    def test_distribution_type_all_valid(self) -> None:
        """All four declared distribution types are accepted."""
        for dt in ("gaussian", "uniform", "lognormal", "triangular"):
            e = DispersionEntry(
                value=1.0, units="%", source="s", rationale="r",
                distribution_type=dt,  # type: ignore[arg-type]
            )
            assert e.distribution_type == dt

    def test_distribution_type_invalid_rejected(self) -> None:
        import pydantic
        with pytest.raises(pydantic.ValidationError):
            DispersionEntry(
                value=1.0, units="%", source="s", rationale="r",
                distribution_type="beta",  # type: ignore[arg-type]
            )

    def test_source_min_length_enforced(self) -> None:
        import pydantic
        with pytest.raises(pydantic.ValidationError):
            DispersionEntry(value=1.0, units="%", source="", rationale="r")

    def test_rationale_min_length_enforced(self) -> None:
        import pydantic
        with pytest.raises(pydantic.ValidationError):
            DispersionEntry(value=1.0, units="%", source="s", rationale="")

    def test_unknown_yaml_section_raises(self, tmp_path: Path) -> None:
        """A YAML with an unrecognised top-level section → ValidationError."""
        import pydantic
        yaml_content = """\
            uncertainty_models:
              unknown_section:
                thing: 1
            """
        p = _write_yaml(tmp_path, yaml_content)
        load_uncertainty_models.cache_clear()
        with pytest.raises(pydantic.ValidationError):
            load_uncertainty_models(p)


# ── Cache behaviour tests ─────────────────────────────────────────────


class TestCacheBehaviour:
    """lru_cache: same path → same object; different path → different object."""

    def test_same_path_returns_same_object(self, tmp_path: Path) -> None:
        p = _write_yaml(tmp_path, _OLD_FORMAT_YAML)
        load_uncertainty_models.cache_clear()
        cfg1 = load_uncertainty_models(p)
        cfg2 = load_uncertainty_models(p)
        assert cfg1 is cfg2

    def test_different_path_returns_different_object(
        self, tmp_path: Path
    ) -> None:
        p1 = tmp_path / "old.yaml"
        p1.write_text(textwrap.dedent(_OLD_FORMAT_YAML), encoding="utf-8")
        p2 = tmp_path / "new.yaml"
        p2.write_text(textwrap.dedent(_NEW_FORMAT_YAML), encoding="utf-8")
        load_uncertainty_models.cache_clear()
        cfg1 = load_uncertainty_models(p1)
        cfg2 = load_uncertainty_models(p2)
        assert cfg1 is not cfg2

    def test_file_not_found_raises(self, tmp_path: Path) -> None:
        load_uncertainty_models.cache_clear()
        with pytest.raises(FileNotFoundError):
            load_uncertainty_models(tmp_path / "nonexistent.yaml")


# ── Public API tests ──────────────────────────────────────────────────


class TestPublicApi:
    """Re-exports from the analyses package public API."""

    def test_import_from_analyses_package(self) -> None:
        from analyses import (  # noqa: F401
            DispersionEntry,
            DispersionsConfig,
            load_uncertainty_models,
        )

    def test_analyses_all_exports(self) -> None:
        import analyses
        assert "load_uncertainty_models" in analyses.__all__
        assert "DispersionsConfig" in analyses.__all__
        assert "DispersionEntry" in analyses.__all__

    def test_default_path_loads_real_yaml(self) -> None:
        """Calling with no args loads the real data/uncertainty_models.yaml."""
        load_uncertainty_models.cache_clear()
        cfg = load_uncertainty_models()
        flat = cfg.legacy_flat()
        # The real YAML has Phase 13 values — verify the canonical set
        assert flat["eip_fpa_sigma_deg"] == pytest.approx(0.3)
        assert flat["density_sigma_pct"] == pytest.approx(15.0)


# ── Projection table guard ────────────────────────────────────────────


class TestProjectionTable:
    """_LEGACY_PROJECTION is complete and internally consistent."""

    def test_projection_table_has_six_entries(self) -> None:
        assert len(_LEGACY_PROJECTION) == 6

    def test_projection_table_keys(self) -> None:
        expected = {
            "eip_fpa_sigma_deg",
            "eip_velocity_sigma_ms",
            "eip_altitude_sigma_km",
            "mass_sigma_pct",
            "cd_sigma_pct",
            "density_sigma_pct",
        }
        assert set(_LEGACY_PROJECTION.keys()) == expected

    def test_projection_table_sections_are_valid_attrs(self) -> None:
        """Every section name in the table is a real DispersionsConfig attribute."""
        dummy = DispersionsConfig()
        for _key, (section_name, _entry_name) in _LEGACY_PROJECTION.items():
            assert hasattr(dummy, section_name), (
                f"_LEGACY_PROJECTION references section {section_name!r} "
                f"which is not a DispersionsConfig attribute."
            )

    def test_from_legacy_flat_round_trips(self) -> None:
        """_from_legacy_flat → legacy_flat() is a lossless round-trip."""
        original = {
            "eip_fpa_sigma_deg": 0.3,
            "eip_velocity_sigma_ms": 50.0,
            "eip_altitude_sigma_km": 2.0,
            "mass_sigma_pct": 3.0,
            "cd_sigma_pct": 5.0,
            "density_sigma_pct": 15.0,
        }
        cfg = _from_legacy_flat(original)
        flat = cfg.legacy_flat()
        for k, v in original.items():
            assert flat[k] == pytest.approx(v), f"Round-trip mismatch on {k}"
