"""Deterministic workspace run identity independent of API presentation."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from schema.scenario_context import ScenarioRunContext

_WORKSPACE_SELECTION_KEYS = (
    "scenario_slug",
    "scenario_configuration",
    "selected_launch_vehicle",
    "selected_launch_provider",
    "selected_host_platform_key",
    "selected_propulsion_system_key",
    "selected_requirement_envelope",
    "thermal_fidelity",
    "entry_tps_fidelity",
    "selected_tps_material",
)


def canonical_workspace_selection(selection: dict[str, Any]) -> dict[str, Any]:
    """Retain only runner-evaluated selection inputs that define workspace identity."""

    return {
        key: selection[key]
        for key in _WORKSPACE_SELECTION_KEYS
        if selection.get(key) is not None
    }


def build_active_workspace_run_context(
    *,
    run_metadata: dict[str, Any],
    stack_metadata: dict[str, Any],
) -> ScenarioRunContext | None:
    scenario = run_metadata.get("selected_scenario")
    if not isinstance(scenario, dict):
        return None
    slug = scenario.get("slug")
    configuration = scenario.get("configuration")
    if not isinstance(slug, str) or not isinstance(configuration, str):
        return None
    stored_selection = run_metadata.get("workspace_selection")
    if isinstance(stored_selection, dict):
        selection = canonical_workspace_selection(stored_selection)
    else:
        # Compatibility for result stores captured before workspace_selection
        # became an explicit runner-owned value.
        selection = {
            key: value
            for key, value in run_metadata.items()
            if key.startswith("selected_") and key != "selected_architecture"
        }
        controls = run_metadata.get("scenario_parameter_controls")
        if isinstance(controls, list):
            selection["scenario_parameter_controls"] = controls
    selection_digest = canonical_context_digest(selection)
    scenario_digest = run_metadata.get("selected_scenario_content_hash")
    if not isinstance(scenario_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", scenario_digest):
        scenario_digest = canonical_context_digest({"slug": slug, "configuration": configuration})
    stack_digest = canonical_context_digest(stack_metadata)
    run_digest = canonical_context_digest(
        {
            "selection_digest": selection_digest,
            "dependency_digests": [scenario_digest, stack_digest],
        }
    )
    return ScenarioRunContext(
        kind="active_workspace",
        run_id=f"wsr-{run_digest[:24]}",
        scenario_key=slug,
        scenario_configuration=configuration,
        selection_digest=selection_digest,
        dependency_digests=(scenario_digest, stack_digest),
    )


def canonical_context_digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()
