"""Compute source_sha hex prefixes for M1 regulatory verbatim blocks.

Phase 30 / Plan 30-02 — CRIT-7 deterministic SHA-256 audit-trail helper.

Usage:
    python tests/schema/_compute_m1_source_shas.py

Reads the CAA pack text from inline string constants and prints the SHA-256
hex prefix for each. Re-running on the same text yields identical hashes
(deterministic). The prefixes are pasted into the YAML files as
`source_sha: <hex>`. The loader (Plan 30-03) recomputes the prefix from
verbatim.text at load time and fails-load on mismatch.

Source: CAA PRE-APPLICATION MEETING PACK.md (Draft 0.2):
    Q1-Q5: §3.1 lines 155-163 (bold "**Question N: " and trailing "**"
        markers stripped per plan §interfaces "Pack notation hygiene").
    Outcomes A-D: §3.1 outcomes table lines 169-172 (pipe-separated rows;
        the markdown-escape ``Ch. 6\\)`` in the pack rendered as ``Ch. 6)``).
    Top callout: §3.1 line 174 ("**Lumai does not have a working hypothesis
        on which outcome is correct.**" — bold markers stripped).
    OSA §5.7: pack lines 281-283 (single paragraph).

SHA prefix length: 12 chars (48 bits) — safely above schema min of 8,
ample collision-resistance for the closed source pack.
"""
from __future__ import annotations

import hashlib

PREFIX_LEN = 12

# Q1 (CAA §3.1, pack line 155).
# Bold "**Question 1: " stripped from front and trailing "**" of bold marker
# removed before the body. Body text follows up to the next blank line.
Q1 = (
    'Is Lumai the "operator" of a space object for M1? '
    "The host bus is the space object. The host provider owns it, commands it, "
    "and controls it in orbit. Lumai's Survival Unit is a payload, not a spacecraft. "
    "However, Lumai procures the mission, and the SU is designed to survive re-entry "
    'and return to Earth. Under the SIA 2018 definition of "operator," does Lumai\'s '
    "role as a hosted payload customer trigger an orbital operator licence obligation?"
)

# Q2 (CAA §3.1, pack line 157).
Q2 = (
    "Does Lumai need an orbital operator licence (CAP 2221 Ch. 6)? "
    "Lumai does not command or control the spacecraft in orbit. The host provider does. "
    "But Lumai procures the launch of a UK-connected payload and operates payload "
    "avionics on board the host bus. Is procurement of a hosted payload slot, combined "
    "with on-board payload operation, sufficient to trigger Chapter 6?"
)

# Q3 (CAA §3.1, pack line 159).
Q3 = (
    "Does Lumai need a return operator licence (CAP 2221 Ch. 8)? "
    "The SU survives re-entry, but Lumai has no de-orbit authority. The host bus performs "
    "the de-orbit burn and Lumai's payload is entirely passive through descent. The SU "
    "has no control over its re-entry trajectory, no separation mechanism, and no "
    'propulsion. Does passive survival of a thermally protected payload fragment '
    'constitute "return" of a space object under Chapter 8?'
)

# Q4 (CAA §3.1, pack line 161).
Q4 = (
    "What jurisdiction applies if the host provider is a non-UK European entity? "
    "If the host bus is owned by a Lithuanian, Danish, or Bulgarian entity (NanoAvionics, "
    "GomSpace, EnduroSat respectively), and launched from a non-UK site, the host bus may "
    "not be subject to UK jurisdiction. The SU contains UK-connected payload and is "
    "operated by a UK company. What is the jurisdictional nexus for CAA?"
)

# Q5 (CAA §3.1, pack line 163).
Q5 = (
    "Does the Outer Space Act 1986 overseas activities licence apply? "
    "Lumai procures launch of a UK-connected payload from a foreign launch site. "
    "This may trigger OSA overseas activity obligations even in the hosted payload "
    "configuration. Does OSA apply when Lumai is a payload customer, not a launch "
    "customer or spacecraft operator?"
)

# Outcomes A-D (CAA §3.1 outcomes table, pack lines 169-172).
# Pipe-separated row content, markdown-escape `Ch. 6\)` rendered as `Ch. 6)`.
OUTCOME_A = (
    'A: Full licensing | Yes (Ch. 6) | Yes (Ch. 8) | Conservative: Lumai is the '
    '"operator" because it procures the mission and its payload returns'
)
OUTCOME_B = (
    'B: Orbital only | Yes (Ch. 6) | No | SU survival is incidental; Lumai has '
    'no active "return" authority'
)
OUTCOME_C = (
    "C: Neither | No | No | Lumai is a payload customer, not an operator; "
    "host provider holds any applicable licences"
)
OUTCOME_D = (
    "D: OSA only | OSA overseas activity | No SIA | SIA does not apply; OSA "
    "overseas activity obligation may apply to Lumai as UK entity procuring "
    "space activity"
)

# Top-of-page callout (CAA §3.1, pack line 174). Bold markers stripped.
TOP_CALLOUT = (
    "Lumai does not have a working hypothesis on which outcome is correct."
)

# OSA §5.7 (CAA pack lines 281-283).
OSA_5_7 = (
    "Does the OSA overseas activities licensing regime apply to Lumai's M1 hosted "
    "payload arrangement and/or the M2 stage-riding arrangement? If so, does Lumai "
    "require an OSA licence in addition to or instead of SIA licences? Does the OSA "
    "obligation attach to the capsule as a UK-connected object returning to Earth, "
    "regardless of the de-orbit authority position?"
)


PACK_TEXTS: dict[str, str] = {
    "Q1": Q1,
    "Q2": Q2,
    "Q3": Q3,
    "Q4": Q4,
    "Q5": Q5,
    "OUTCOME_A": OUTCOME_A,
    "OUTCOME_B": OUTCOME_B,
    "OUTCOME_C": OUTCOME_C,
    "OUTCOME_D": OUTCOME_D,
    "TOP_CALLOUT": TOP_CALLOUT,
    "OSA_5_7": OSA_5_7,
}


def compute_shas(prefix_len: int = PREFIX_LEN) -> dict[str, str]:
    """Return label -> SHA-256(text)[:prefix_len] mapping. Deterministic."""
    return {
        label: hashlib.sha256(text.encode("utf-8")).hexdigest()[:prefix_len]
        for label, text in PACK_TEXTS.items()
    }


def main() -> None:
    shas = compute_shas()
    print(f"# M1 regulatory posture source_sha values (prefix length = {PREFIX_LEN})")
    print(f"# Re-run `python tests/schema/_compute_m1_source_shas.py` to reproduce.")
    print()
    for label, sha in shas.items():
        print(f"{label}: source_sha: {sha}")
    print()
    print("# Full text/sha pairs (for YAML transcription audit):")
    for label, text in PACK_TEXTS.items():
        print()
        print(f"--- {label} ---")
        print(f"sha: {shas[label]}")
        print(f"len: {len(text)} chars")
        print(f"text: {text!r}")


if __name__ == "__main__":
    main()
