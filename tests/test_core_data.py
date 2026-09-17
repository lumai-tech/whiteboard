from __future__ import annotations

"""Tests for core.data — Data open container."""

import pytest


def test_data_smoke() -> None:
    """Empty Data() constructs without error."""
    from core.data import Data

    d = Data()
    assert d is not None


def test_data_attribute_and_dict_access() -> None:
    """Test 1: Data() supports both d['key'] and d.key access for the same value."""
    from core.data import Data

    d = Data(key=42)
    assert d["key"] == 42
    assert d.key == 42  # type: ignore[attr-defined]


def test_data_get_and_append() -> None:
    """Test 2: Data.get('missing', default) returns default; Data.append('x', 1) sets x to 1."""
    from core.data import Data

    d = Data()
    assert d.get("missing", "default") == "default"
    d.append("x", 1)
    assert d["x"] == 1


def test_data_contains_and_iter() -> None:
    """Test 3: 'key' in Data(key=1) returns True; iter(Data(a=1, b=2)) yields {'a','b'}."""
    from core.data import Data

    d1 = Data(key=1)
    assert "key" in d1
    assert "other" not in d1

    d2 = Data(a=1, b=2)
    assert set(d2) == {"a", "b"}
