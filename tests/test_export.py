"""Tests for retired compatibility export surface in process/export.py."""
from __future__ import annotations

from pathlib import Path

import pytest

from process.export import CompatibilityExportRetired, assemble_export


def test_assemble_export_compatibility_path_is_retired() -> None:
    with pytest.raises(CompatibilityExportRetired):
        assemble_export()


def test_no_knowledge_imports() -> None:
    """process/export.py must not import from knowledge.* — D-02 process-layer rule."""
    src = Path("process/export.py").read_text()
    body = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
    assert "from knowledge." not in body
    assert "import knowledge." not in body
