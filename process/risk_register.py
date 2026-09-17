from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from analyses.requirements_risk.risk import format_risk_statement, risk_score
from schema.mission_model import MissionModel

OUTPUT_PATH = "outputs/risk_register.json"


def run_risk_register(mission: MissionModel) -> None:
    """Enrich MISSION.yaml risks with P×I scores and IF/THEN statements.

    Writes outputs/risk_register.json as a JSON array. Each entry contains
    all original MISSION.yaml risk fields plus: risk_statement, score, colour,
    action_level (from knowledge/risk.risk_score).

    Args:
        mission: Validated MissionModel instance.
    """
    risks = mission.risks or []
    if not risks:
        print("risk_register: no risks defined in MISSION.yaml; writing empty array")
        Path(OUTPUT_PATH).write_text("[]")
        return

    enriched: list[dict[str, Any]] = []
    for risk in risks:
        rs = risk_score(risk.probability, risk.impact)
        stmt = format_risk_statement(risk.condition, risk.consequence)
        enriched.append({
            "id": risk.id,
            "title": risk.title,
            "condition": risk.condition,
            "consequence": risk.consequence,
            "risk_statement": stmt,
            "probability": risk.probability,
            "impact": risk.impact,
            "score": rs.score,
            "colour": rs.colour,
            "action_level": rs.action_level,
            "owner": risk.owner,
            "mitigation_status": risk.mitigation_status,
            "trl": risk.trl,
        })

    Path(OUTPUT_PATH).write_text(json.dumps(enriched, indent=2, sort_keys=True))
    print(f"risk_register: wrote {len(enriched)} risks to {OUTPUT_PATH}")
