from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from process.platform.api._constants import (
    _SCENARIO_SWITCH_CACHE_MAX_ENTRIES,
    _SCENARIO_SWITCH_CACHE_TTL_SECONDS,
)
from process.platform.api.routers import compatibility as compatibility_routes
from process.platform.api.routers import conops as conops_routes
from process.platform.api.routers import entry as entry_routes
from process.platform.api.routers import entry_descent as entry_descent_routes
from process.platform.api.routers import meta as meta_routes
from process.platform.api.routers import mission as mission_routes
from process.platform.api.routers import payload as payload_routes
from process.platform.api.routers import plots as plots_routes
from process.platform.api.routers import programme as programme_routes
from process.platform.api.routers import safety as safety_routes
from process.platform.api.routers import scenario as scenario_routes
from process.platform.api.routers import system as system_routes
from process.platform.runner import PlatformRunner

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_RECOVERY_TARGETING_EVIDENCE_PATH = (
    _PROJECT_ROOT / "data/evidence/recovery-targeting/site-vehicle-screening-v1.json"
)


def create_app(
    result_store_path: Path | str = "outputs/platform_result_store.json",
    mission_path: Path | str = "MISSION.yaml",
    stack_path: Path | str = "data/analysis_stacks/default.yaml",
    trade_study_path: Path | str = "outputs/trade_study.json",
    recovery_targeting_evidence_path: Path | str | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Lumai Platform API",
        version="2.0",
        description="Read/query API over platform result-store artifacts.",
    )
    app.add_middleware(
        CORSMiddleware,
        # Vite advances from its requested 5173 port when an existing local
        # workspace is open. Keep the narrowly scoped development range usable
        # without allowing arbitrary web origins.
        allow_origin_regex=r"^http://127\.0\.0\.1:517[3-9]$",
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    app.state.result_store_path = Path(result_store_path)
    app.state.mission_path = Path(mission_path)
    app.state.stack_path = Path(stack_path)
    app.state.trade_study_path = Path(trade_study_path)
    configured_evidence_path = (
        recovery_targeting_evidence_path
        or os.environ.get("LUMAI_RECOVERY_TARGETING_EVIDENCE_PATH")
        or _DEFAULT_RECOVERY_TARGETING_EVIDENCE_PATH
    )
    app.state.recovery_targeting_evidence_path = Path(configured_evidence_path)
    app.state.platform_runner = PlatformRunner()
    setattr(app.state, "project_root", _PROJECT_ROOT)
    app.state.scenario_switch_lock = threading.Lock()
    app.state.scenario_switch_cache: dict[str, dict[str, Any]] = {}
    app.state.scenario_switch_cache_ttl_seconds = _SCENARIO_SWITCH_CACHE_TTL_SECONDS
    app.state.scenario_switch_cache_max_entries = _SCENARIO_SWITCH_CACHE_MAX_ENTRIES

    meta_routes.register(app)





    mission_routes.register(app)

    safety_routes.register(app)

    system_routes.register(app)

    payload_routes.register(app)


    programme_routes.register(app)

    entry_routes.register(app)

    entry_descent_routes.register(app)

    conops_routes.register(app)

    compatibility_routes.register(app)


    scenario_routes.register(app)


























    plots_routes.register(app)




    return app
