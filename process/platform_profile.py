from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from time import perf_counter
from typing import Any

_PROCESS_DIR = Path(__file__).resolve().parent
if sys.path and Path(sys.path[0]).resolve() == _PROCESS_DIR:
    sys.path.pop(0)
_PROJECT_ROOT = _PROCESS_DIR.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from process.platform.runner import PlatformRunner


def parse_scenario_sequence(raw: str) -> list[tuple[str, str]]:
    """Parse comma-separated ``slug:configuration`` scenario identities."""
    entries = [entry.strip() for entry in str(raw).split(",") if entry.strip()]
    if not entries:
        raise ValueError("scenario sequence is empty")
    scenarios: list[tuple[str, str]] = []
    for entry in entries:
        slug, separator, configuration = entry.partition(":")
        if not separator or not slug.strip() or not configuration.strip():
            raise ValueError(
                "scenario sequence entries must use 'slug:configuration' form"
            )
        scenarios.append((slug.strip(), configuration.strip()))
    return scenarios


def _selection_with_overrides(
    *,
    scenario_slug: str,
    scenario_configuration: str,
    launch_vehicle: str | None,
    launch_provider: str | None,
    host_platform_key: str | None,
    entry_tps_fidelity: str | None,
    tps_material: str | None,
) -> dict[str, str | None]:
    selection: dict[str, str | None] = {
        "scenario_slug": scenario_slug,
        "scenario_configuration": scenario_configuration,
    }
    if launch_vehicle:
        selection["selected_launch_vehicle"] = launch_vehicle
    if launch_provider:
        selection["selected_launch_provider"] = launch_provider
    if host_platform_key:
        selection["selected_host_platform_key"] = host_platform_key
    if entry_tps_fidelity:
        selection["entry_tps_fidelity"] = entry_tps_fidelity
    if tps_material:
        selection["selected_tps_material"] = tps_material
    return selection


def build_scenario_profile(
    *,
    runner: PlatformRunner,
    mission_path: Path,
    stack_path: Path,
    scenarios: list[tuple[str, str]],
    launch_vehicle: str | None = None,
    launch_provider: str | None = None,
    host_platform_key: str | None = None,
    entry_tps_fidelity: str | None = None,
    tps_material: str | None = None,
    top_modules: int = 8,
) -> dict[str, Any]:
    runs: list[dict[str, Any]] = []
    aggregate_module_totals: dict[str, int] = defaultdict(int)

    for idx, (scenario_slug, scenario_configuration) in enumerate(scenarios, start=1):
        selection = _selection_with_overrides(
            scenario_slug=scenario_slug,
            scenario_configuration=scenario_configuration,
            launch_vehicle=launch_vehicle,
            launch_provider=launch_provider,
            host_platform_key=host_platform_key,
            entry_tps_fidelity=entry_tps_fidelity,
            tps_material=tps_material,
        )
        wall_started = perf_counter()
        store = runner.run(mission_path, stack_path, selection)
        wall_elapsed_ms = max(0, int((perf_counter() - wall_started) * 1000))
        profile = store.run_metadata.get("execution_profile", {})
        module_timings = profile.get("module_timings", [])
        normalized_module_timings = [
            row
            for row in module_timings
            if isinstance(row, dict) and isinstance(row.get("module_id"), str)
        ]
        for row in normalized_module_timings:
            elapsed_ms = row.get("elapsed_ms")
            if isinstance(elapsed_ms, int | float):
                aggregate_module_totals[row["module_id"]] += int(elapsed_ms)

        top_ranked = sorted(
            normalized_module_timings,
            key=lambda row: int(row.get("elapsed_ms", 0)),
            reverse=True,
        )[: max(top_modules, 1)]
        runs.append(
            {
                "index": idx,
                "selected_scenario": store.run_metadata.get(
                    "selected_scenario",
                    {"slug": scenario_slug, "configuration": scenario_configuration},
                ),
                "concept": store.run_metadata.get("selected_concept"),
                "selection": selection,
                "wall_elapsed_ms": wall_elapsed_ms,
                "execution_profile": profile,
                "top_modules": top_ranked,
            }
        )

    aggregate_top_modules = [
        {"module_id": module_id, "elapsed_ms": elapsed_ms}
        for module_id, elapsed_ms in sorted(
            aggregate_module_totals.items(),
            key=lambda item: item[1],
            reverse=True,
        )[: max(top_modules, 1)]
    ]
    return {
        "schema_version": "1.0",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "mission_path": str(mission_path),
        "stack_path": str(stack_path),
        "scenario_sequence": [
            {"slug": slug, "configuration": configuration}
            for slug, configuration in scenarios
        ],
        "run_count": len(runs),
        "runs": runs,
        "aggregate_top_modules": aggregate_top_modules,
    }


def summarize_profile(payload: dict[str, Any], *, top_modules: int = 3) -> list[str]:
    lines = [
        "platform scenario profile summary",
        f"runs={payload.get('run_count', 0)}",
    ]
    runs = payload.get("runs", [])
    for run in runs:
        selected_scenario = run.get("selected_scenario")
        scenario_label = "unknown"
        if isinstance(selected_scenario, dict):
            slug = selected_scenario.get("slug")
            configuration = selected_scenario.get("configuration")
            if isinstance(slug, str) and isinstance(configuration, str):
                scenario_label = f"{slug}:{configuration}"
        wall_ms = int(run.get("wall_elapsed_ms") or 0)
        execution_profile = run.get("execution_profile") or {}
        total_ms = int(execution_profile.get("total_ms") or 0)
        top = run.get("top_modules") or []
        if not isinstance(top, list):
            top = []
        top_entries: list[str] = []
        for row in top[: max(top_modules, 1)]:
            if not isinstance(row, dict):
                continue
            module_id = row.get("module_id")
            elapsed_ms = row.get("elapsed_ms")
            if isinstance(module_id, str) and isinstance(elapsed_ms, int | float):
                top_entries.append(f"{module_id}:{int(elapsed_ms)}ms")
        lines.append(
            f"[{int(run.get('index') or 0)}] {scenario_label} wall={wall_ms}ms runner={total_ms}ms "
            f"top={', '.join(top_entries) if top_entries else 'n/a'}"
        )
    aggregate = payload.get("aggregate_top_modules")
    if isinstance(aggregate, list) and aggregate:
        aggregate_text: list[str] = []
        for row in aggregate[: max(top_modules, 1)]:
            if not isinstance(row, dict):
                continue
            module_id = row.get("module_id")
            elapsed_ms = row.get("elapsed_ms")
            if isinstance(module_id, str) and isinstance(elapsed_ms, int | float):
                aggregate_text.append(f"{module_id}:{int(elapsed_ms)}ms")
        if aggregate_text:
            lines.append(f"aggregate_top={', '.join(aggregate_text)}")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Profile platform scenario recomposition timing for a scenario-switch sequence."
        )
    )
    parser.add_argument("--mission", default="MISSION.yaml")
    parser.add_argument("--stack", default="data/analysis_stacks/default.yaml")
    parser.add_argument(
        "--scenario-sequence",
        default="bus_capsule_return:pioneer,hosted_reentry:data_only,bus_capsule_return:pioneer",
        help="Comma-separated scenario keys, e.g. bus_capsule_return:pioneer,hosted_reentry:data_only",
    )
    parser.add_argument("--launch-vehicle", default=None)
    parser.add_argument("--launch-provider", default=None)
    parser.add_argument("--host-platform-key", default=None)
    parser.add_argument("--entry-tps-fidelity", default=None)
    parser.add_argument("--tps-material", default=None)
    parser.add_argument("--top-modules", type=int, default=8)
    parser.add_argument("--out", default="outputs/platform_scenario_profile.json")
    args = parser.parse_args()

    scenarios = parse_scenario_sequence(args.scenario_sequence)
    mission_path = Path(args.mission)
    stack_path = Path(args.stack)
    payload = build_scenario_profile(
        runner=PlatformRunner(),
        mission_path=mission_path,
        stack_path=stack_path,
        scenarios=scenarios,
        launch_vehicle=args.launch_vehicle,
        launch_provider=args.launch_provider,
        host_platform_key=args.host_platform_key,
        entry_tps_fidelity=args.entry_tps_fidelity,
        tps_material=args.tps_material,
        top_modules=args.top_modules,
    )
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2))

    print(f"platform scenario profile written to {out_path}")
    for line in summarize_profile(payload, top_modules=min(max(args.top_modules, 1), 3)):
        print(line)


if __name__ == "__main__":
    main()
