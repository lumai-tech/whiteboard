"""P40B Ec evidence table renderer — deterministic YAML → Markdown.

Reads `data/catalogue/regulatory/ec_evidence_summary.yaml` (the source of
truth) and writes `CAA/ec_evidence_table.md` (the rendered artefact for
the CAA pre-application pack annex).

Per P40B D3=c authorisation discipline (2026-06-15): the render must be
DETERMINISTIC and checked into the repo. Run via `make render-ec-table`.
If the YAML changes, the Markdown must be regenerated — drift between
the two is a process error, not a content shift.

Usage:
    python tools/render_ec_table.py
    # or
    make render-ec-table

The script exits non-zero if the YAML cannot be parsed or if any
required field is missing. The rendered Markdown is over-written
in place; do NOT hand-edit the Markdown.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent
_YAML_PATH = _REPO_ROOT / "data" / "catalogue" / "regulatory" / "ec_evidence_summary.yaml"
_MD_PATH = _REPO_ROOT / "CAA" / "ec_evidence_table.md"


def _format_ec_bound(value: float) -> str:
    """Format ec_bound for the rendered Markdown — '0.0 (design bound)'
    for the recovery branch, scientific notation for the destructive case."""
    if value == 0.0:
        return "0.0 (design bound)"
    return f"{value:.3e}"


def _format_margin(value: float) -> str:
    """Format bound_margin_factor — '∞' for inf, fixed decimal otherwise."""
    if math.isinf(value):
        return "∞"
    return f"{value:.1f}×"


def _format_rho_pop_status(status: str, pending: str | None) -> str:
    if status == "OPEN" and pending:
        return f"OPEN — pending: {pending}"
    return status


def render(yaml_path: Path, md_path: Path) -> None:
    raw = yaml.safe_load(yaml_path.read_text())
    if not isinstance(raw, dict):
        raise ValueError(f"{yaml_path}: root must be a mapping")

    threshold = raw["threshold"]
    entries = raw["entries"]
    version = raw.get("version", "?")

    lines: list[str] = []
    lines.append("# Ec Evidence Summary")
    lines.append("")
    lines.append(
        f"**Auto-rendered** from `{yaml_path.relative_to(_REPO_ROOT)}` "
        f"by `{Path(__file__).relative_to(_REPO_ROOT)}`. **Do not hand-edit.** "
        f"Run `make render-ec-table` to regenerate."
    )
    lines.append("")
    lines.append(f"- **Version:** `{version}`")
    lines.append(
        f"- **Threshold:** `{threshold['value']:.0e}` "
        f"({threshold['source']})"
    )
    lines.append("")

    # Per-architecture summary table
    lines.append("## Per-architecture summary")
    lines.append("")
    lines.append(
        "| Architecture | Mission | Method | Ec bound | Margin | Evidence quality | ρ_pop status |"
    )
    lines.append(
        "|---|---|---|---:|---:|---|---|"
    )
    for entry in entries:
        rho_pop_str = _format_rho_pop_status(
            entry.get("rho_pop_status", "?"), entry.get("rho_pop_pending")
        )
        lines.append(
            f"| `{entry['architecture']}` "
            f"| {entry['mission_id']} "
            f"| `{entry['method']}` "
            f"| {_format_ec_bound(float(entry['ec_bound']))} "
            f"| {_format_margin(float(entry['bound_margin_factor']))} "
            f"| {entry['evidence_quality']} "
            f"| {rho_pop_str} |"
        )
    lines.append("")

    # Per-architecture detailed rationale + provenance
    lines.append("## Per-architecture detail")
    lines.append("")
    for entry in entries:
        arch = entry["architecture"]
        lines.append(f"### `{arch}` (mission {entry['mission_id']})")
        lines.append("")
        lines.append(f"- **Method:** `{entry['method']}`")
        method_note = entry.get("method_note") or ""
        if method_note:
            lines.append(f"- **Method note:** {method_note}")
        lines.append(f"- **Evidence quality:** {entry['evidence_quality']}")
        lines.append(
            f"- **Ec bound:** {_format_ec_bound(float(entry['ec_bound']))}"
        )
        lines.append(
            f"- **Margin factor:** {_format_margin(float(entry['bound_margin_factor']))} under threshold"
        )

        # FAA formula constituents
        pd = entry.get("pd")
        pp = entry.get("pp")
        if pd is not None or pp is not None:
            pd_str = f"{pd:.3f}" if pd is not None else "N/A (destructive)"
            pp_str = f"{pp:.3f}" if pp is not None else "N/A (destructive)"
            lines.append(f"- **Pd:** {pd_str}")
            lines.append(f"- **Pp:** {pp_str}")
        lines.append(f"- **Ac:** {entry['ac_m2']:.3f} m² ({entry['ac_source']})")
        lines.append(
            f"- **ρ_pop strategy:** {entry['rho_pop_strategy']}"
        )
        lines.append(
            f"- **ρ_pop status:** "
            f"{_format_rho_pop_status(entry['rho_pop_status'], entry.get('rho_pop_pending'))}"
        )
        lines.append("")
        lines.append("**Rationale:**")
        lines.append("")
        lines.append(f"> {entry['rationale']}")
        lines.append("")
        lines.append(
            f"**Mission-design decision:** {entry['mission_design_decision']}"
        )
        lines.append("")
        lines.append(f"**Source code:** `{entry['source_path']}`")
        lines.append("")
        lines.append("---")
        lines.append("")

    # Threshold + provenance footer
    lines.append("## Threshold provenance")
    lines.append("")
    lines.append(f"- **Value:** `{threshold['value']:.0e}`")
    lines.append(f"- **Source:** {threshold['source']}")
    if threshold.get("source_url"):
        lines.append(f"- **URL:** <{threshold['source_url']}>")
    lines.append("")

    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n".join(lines))
    print(f"Rendered {md_path.relative_to(_REPO_ROOT)} from {yaml_path.relative_to(_REPO_ROOT)}")


def main() -> int:
    try:
        render(_YAML_PATH, _MD_PATH)
        return 0
    except (KeyError, ValueError, yaml.YAMLError) as exc:
        print(f"ERROR: render_ec_table failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
