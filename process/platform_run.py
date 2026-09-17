from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_PROCESS_DIR = Path(__file__).resolve().parent
if sys.path and Path(sys.path[0]).resolve() == _PROCESS_DIR:
    sys.path.pop(0)
_PROJECT_ROOT = _PROCESS_DIR.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from process.platform.export import (
    write_platform_canonical_export,
    write_platform_export,
)
from process.platform.runner import PlatformRunner


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the platform-evolution headless proof path.")
    parser.add_argument("--mission", default="MISSION.yaml")
    parser.add_argument("--stack", default="data/analysis_stacks/default.yaml")
    parser.add_argument("--out", default="outputs/platform_result_store.json")
    parser.add_argument("--export", default="outputs/platform_export.json")
    parser.add_argument(
        "--canonical-export",
        default="outputs/whiteboard_export.platform_adapter.json",
    )
    parser.add_argument("--scenario-slug", default=None)
    parser.add_argument("--scenario-configuration", default=None)
    parser.add_argument(
        "--selection-from-export",
        default=None,
        help="Read selected scenario identity from a platform result-store export payload.",
    )
    args = parser.parse_args()

    selection = {
        "scenario_slug": "hosted_reentry",
        "scenario_configuration": "data_only",
    }
    if (args.scenario_slug is None) != (args.scenario_configuration is None):
        raise ValueError("--scenario-slug and --scenario-configuration must be supplied together")
    if args.scenario_slug is not None:
        selection["scenario_slug"] = str(args.scenario_slug)
        selection["scenario_configuration"] = str(args.scenario_configuration)
    if args.selection_from_export:
        payload = json.loads(Path(args.selection_from_export).read_text())
        run_metadata = payload.get("run_metadata", {})
        selected_scenario = run_metadata.get("selected_scenario") if isinstance(run_metadata, dict) else None
        if not isinstance(selected_scenario, dict):
            raise ValueError(
                "selection-from-export payload has no run_metadata.selected_scenario"
            )
        scenario_slug = selected_scenario.get("slug")
        scenario_configuration = selected_scenario.get("configuration")
        if not isinstance(scenario_slug, str) or not scenario_slug:
            raise ValueError("selection-from-export selected_scenario.slug must be a non-empty string")
        if not isinstance(scenario_configuration, str) or not scenario_configuration:
            raise ValueError(
                "selection-from-export selected_scenario.configuration must be a non-empty string"
            )
        selection = {
            "scenario_slug": scenario_slug,
            "scenario_configuration": scenario_configuration,
        }

    store = PlatformRunner().run(
        Path(args.mission),
        Path(args.stack),
        selection,
    )
    store.write_json(args.out)
    write_platform_export(store, args.export)
    write_platform_canonical_export(store, args.canonical_export)
    print(f"platform result store written to {args.out}")
    print(f"platform export written to {args.export}")
    print(f"platform canonical-export adapter written to {args.canonical_export}")


if __name__ == "__main__":
    main()
