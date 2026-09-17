"""Command-line configuration coverage for the platform API launcher."""

from __future__ import annotations

import sys
from pathlib import Path

from process import platform_api


def test_platform_api_launcher_passes_explicit_recovery_targeting_evidence(
    monkeypatch,
    tmp_path: Path,
) -> None:
    artifact_path = tmp_path / "recovery-targeting-evidence.json"
    captured: dict[str, object] = {}

    def fake_run(app, **kwargs) -> None:  # type: ignore[no-untyped-def]
        captured["app"] = app
        captured["kwargs"] = kwargs

    monkeypatch.setattr(platform_api.uvicorn, "run", fake_run)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "platform_api.py",
            "--recovery-targeting-evidence",
            str(artifact_path),
        ],
    )

    platform_api.main()

    assert captured["app"].state.recovery_targeting_evidence_path == artifact_path
