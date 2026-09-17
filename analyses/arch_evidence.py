from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional


class EvidenceQuality(str, Enum):
    CONFIRMED    = "CONFIRMED"     # documented, traceable source
    PRELIMINARY  = "PRELIMINARY"   # verbal or draft commitment, needs confirmation
    ASSUMED      = "ASSUMED"       # engineering judgement, no external source yet
    NOT_ASSESSED = "NOT_ASSESSED"  # no analysis or engagement attempted


class EngagementStatus(str, Enum):
    REQUIRED    = "REQUIRED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETE    = "COMPLETE"
    NA          = "N/A"


@dataclass(frozen=True)
class EvidenceRecord:
    driver:              str               # matches Driver Closure Table row name
    claim:               str               # the factual assertion
    evidence_source:     str               # document, spec, verbal, etc.
    evidence_quality:    EvidenceQuality
    engagement_required: bool
    owner:               str               # external party or "Lumai"
    engagement_status:   EngagementStatus = EngagementStatus.NA
    # Phase 22 / Plan 01 — qualification campaign extensions (all backward-compatible).
    # Absent values default to None so existing 7-field constructions remain valid.
    qualification_type:  Optional[str]   = None   # arc_jet | tvac | vibration | shock | emi |
                                                  # biology_payload | range_safety |
                                                  # launch_interface | structural
    validates_driver:    Optional[str]   = None   # physics driver this test validates
    lead_time_weeks:     Optional[int]   = None
    cost_estimate_gbp:   Optional[float] = None
    cost_confidence:     Optional[str]   = None   # CONFIRMED | PRELIMINARY | ASSUMED


@dataclass
class ArchitectureEvidenceSet:
    architecture_tag:  str
    records:           dict[str, EvidenceRecord]  # keyed by driver name

    def get(self, driver: str) -> Optional[EvidenceRecord]:
        return self.records.get(driver)

    def engagement_checklist(self) -> list[EvidenceRecord]:
        """Return all records requiring external engagement, sorted by owner."""
        return sorted(
            [r for r in self.records.values() if r.engagement_required],
            key=lambda r: r.owner,
        )

    def closure_status(self, driver: str) -> str:
        """Map evidence quality to Driver Closure Table status token."""
        rec = self.get(driver)
        if rec is None:
            return "N/A"
        return {
            EvidenceQuality.CONFIRMED:    "CLOSED",
            EvidenceQuality.PRELIMINARY:  "OPEN",
            EvidenceQuality.ASSUMED:      "OPEN",
            EvidenceQuality.NOT_ASSESSED: "INFEASIBLE",
        }[rec.evidence_quality]

    def pathway_for_driver(self, driver_id: str) -> "str | None":
        """Reverse-lookup: find the qualification_type of the record that
        validates `driver_id`, scanning all records in this set.

        Per P43 Bundle A D1: first match by dict insertion order;
        deterministic. Returns the matching record's
        `qualification_type` string (e.g., "tvac", "arc_jet",
        "structural", "range_safety"), or None if no record validates
        the driver.

        Note: `validates_driver` is keyed to the qualification campaign
        (the test/document that validates the driver), NOT to the
        driver directly via `self.records[driver_id]`. The reverse
        lookup scans for the matching `validates_driver` field across
        all records — the record's own key in `self.records` is the
        EvidenceRecord's `driver` field (e.g., "biology_payload_tvac"),
        which differs from the driver it VALIDATES (e.g.,
        "biology_minimum").

        Multi-record-same-driver case: when future qualification
        campaigns produce overlapping records (e.g., coupon + system
        arc-jet tests both validating "tps_mass_fraction"), the
        priority rule will be highest-TRL wins (coupon → integrated
        → system progression). Not implemented in Bundle A — current
        data has no overlap; flagged as future work when real data
        lands.
        """
        for record in self.records.values():
            if getattr(record, "validates_driver", None) == driver_id:
                return getattr(record, "qualification_type", None)
        return None


def load_arch_evidence(concept_dict: dict[str, Any]) -> ArchitectureEvidenceSet:
    """Parse arch_evidence block from a MISSION.yaml concept dict."""
    tag = str(concept_dict.get("architecture", concept_dict["name"]))
    raw = concept_dict.get("arch_evidence", {})
    records: dict[str, EvidenceRecord] = {}
    for driver_name, entry in raw.items():
        # Phase 22 / Plan 01 — parse optional qualification fields.
        # `entry.get(...) or None` collapses empty strings to None for str fields;
        # int/float fields use explicit `is not None` check to preserve 0 and 0.0.
        raw_lead = entry.get("lead_time_weeks")
        raw_cost = entry.get("cost_estimate_gbp")
        records[driver_name] = EvidenceRecord(
            driver=driver_name,
            claim=entry["claim"],
            evidence_source=entry["evidence_source"],
            evidence_quality=EvidenceQuality(entry["evidence_quality"]),
            engagement_required=bool(entry.get("engagement_required", False)),
            owner=entry.get("owner", "Lumai"),
            engagement_status=EngagementStatus(
                entry.get("engagement_status", "N/A")
            ),
            qualification_type=(entry.get("qualification_type") or None),
            validates_driver=(entry.get("validates_driver") or None),
            lead_time_weeks=(int(raw_lead) if raw_lead is not None else None),
            cost_estimate_gbp=(float(raw_cost) if raw_cost is not None else None),
            cost_confidence=(entry.get("cost_confidence") or None),
        )
    return ArchitectureEvidenceSet(architecture_tag=tag, records=records)
