from __future__ import annotations

from process import runtime_mode


def test_segment_walker_runtime_mode_is_true() -> None:
    assert runtime_mode.USE_SEGMENT_WALKER is True


def test_legacy_runtime_opt_in_symbols_removed() -> None:
    assert not hasattr(runtime_mode, "LEGACY_MDA_OPT_IN_ENV")
    assert not hasattr(runtime_mode, "LEGACY_MDA_FALLBACK_ENABLED")
