from __future__ import annotations

import subprocess
import sys


def test_process_platform_import_does_not_load_dash() -> None:
    code = (
        "import process.platform, sys; "
        "loaded=[m for m in sys.modules if m == 'dash' or m.startswith('dash.')]; "
        "print(loaded); "
        "raise SystemExit(1 if loaded else 0)"
    )

    result = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_process_platform_api_import_does_not_load_dash() -> None:
    code = (
        "import process.platform.api, sys; "
        "loaded=[m for m in sys.modules if m == 'dash' or m.startswith('dash.')]; "
        "print(loaded); "
        "raise SystemExit(1 if loaded else 0)"
    )

    result = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
