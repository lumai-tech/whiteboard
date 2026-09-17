"""Import all analyses modules — catches circular imports (BUILD-03)."""
from __future__ import annotations


def test_import_types() -> None:
    from analyses import types
    assert types


def test_import_trajectory() -> None:
    from analyses.astrodynamics import trajectory
    assert trajectory


def test_import_thermal() -> None:
    from analyses.structures import thermal
    assert thermal


def test_import_mass() -> None:
    from analyses.structures import mass
    assert mass


def test_import_atmosphere() -> None:
    from analyses.astrodynamics import atmosphere
    assert atmosphere


def test_all_together() -> None:
    from analyses.astrodynamics import atmosphere, trajectory
    from analyses.structures import mass, thermal
    from analyses import types
    assert all([atmosphere, mass, thermal, trajectory, types])


def test_available_methods_present() -> None:
    from analyses.astrodynamics import atmosphere, trajectory
    from analyses.structures import mass, thermal
    assert "smith_ballistic" in trajectory.AVAILABLE_METHODS
    assert "sutton_graves" in thermal.AVAILABLE_METHODS
    assert "hybrid_hbi_recession" in thermal.AVAILABLE_METHODS
    assert "closed_loop" in mass.AVAILABLE_METHODS
    assert "recovery_parachute" in mass.AVAILABLE_METHODS
    assert "exponential" in atmosphere.AVAILABLE_METHODS
