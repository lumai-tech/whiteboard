from __future__ import annotations

import argparse
import sys
from pathlib import Path

_PROCESS_DIR = Path(__file__).resolve().parent
sys.path = [
    entry
    for entry in sys.path
    if Path(entry or ".").resolve() != _PROCESS_DIR
]
_PROJECT_ROOT = _PROCESS_DIR.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import uvicorn

from process.platform.api import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the platform read/query API server.")
    parser.add_argument("--store", default="outputs/platform_result_store.json")
    parser.add_argument(
        "--recovery-targeting-evidence",
        type=Path,
        help="Override the bundled recovery-targeting evidence package.",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8060)
    args = parser.parse_args()

    uvicorn.run(
        create_app(
            args.store,
            recovery_targeting_evidence_path=args.recovery_targeting_evidence,
        ),
        host=args.host,
        port=args.port,
        reload=False,
        http="h11",
        ws="none",
    )


if __name__ == "__main__":
    main()
