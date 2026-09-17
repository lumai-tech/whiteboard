"""components/cubesat_platform.py — CubeSat host-platform reference database.

Physical dimensions, stability applicability flags, and lookup helpers for the
CubeSat platforms used in the Hosted_IOD mission architecture.

Dimensions are external envelope from published vendor datasheets.
CubeSat standard (CDS v13):
  1U = 100 × 100 × 113.5 mm
  3U = 100 × 100 × 340.5 mm
  6U = 226.3 × 100 × 340.5 mm  (two 3U side by side — "wide 6U")
  8U = 226.3 × 100 × 452.0 mm  (2 wide × 4 tall, vendor-specific)
"""
from __future__ import annotations

from typing import Any

_PLATFORM_DB: dict[str, dict[str, Any]] = {
    "aac_clyde_epic_6u": {
        "vendor": "AAC Clyde Space",
        "model": "EPIC 6U + PM200",
        "form_factor": "6U",
        "length_m": 0.3405,   # CDS v13 standard (3U long-axis)
        "width_m":  0.2263,   # CDS 6U wide-axis (2 × 1U columns)
        "height_m": 0.1000,   # CDS 1U profile height
        "rail_d_m": 0.0085,
        "passive_stability_applicable": True,
        "source": "AAC Clyde Space EPIC 6U datasheet (aac-clyde.space); CDS v13 §3.2",
    },
    "endurosat_8u": {
        "vendor": "EnduroSat",
        "model": "8U Platform + IFM Nano",
        "form_factor": "8U",
        "length_m": 0.4525,   # 4 × 1U in long axis (EnduroSat 8U datasheet)
        "width_m":  0.2263,   # 2 × 1U wide
        "height_m": 0.1000,
        "rail_d_m": 0.0085,
        "passive_stability_applicable": True,
        "source": "EnduroSat 8U Platform datasheet (endurosat.com)",
    },
    "sstl_cube_8u": {
        "vendor": "SSTL",
        "model": "SSTL Cube-Signal",
        "form_factor": "8U",
        # Near-cubic form factor: 2U × 2U × 2U (CDS: 2×113.5 mm long, 2×100 mm cross-section).
        # Exact dims export-controlled; estimated from Cube-Signal product page (sstl.co.uk).
        "length_m": 0.2270,   # ESTIMATED — 2 × 113.5 mm (CDS 2U long axis)
        "width_m":  0.2000,   # ESTIMATED — 2 × 100 mm
        "height_m": 0.2000,   # ESTIMATED — 2 × 100 mm
        "rail_d_m": 0.0085,
        # L/h ≈ 1.14 — near-cubic. No aerodynamically preferred orientation exists;
        # all three axes are equivalent. Passive mass-distribution stability does not apply.
        "passive_stability_applicable": False,
        "passive_stability_reason": (
            "Near-cubic form factor (L/h ≈ 1.14, 2U×2U×2U). All faces subtend similar "
            "aerodynamic areas — no preferred entry orientation exists. A CG forward of "
            "the geometric centre provides no meaningful aerodynamic restoring moment "
            "because the vehicle has equal probability of presenting any face to the "
            "freestream at EIP. Attitude at entry will be random; tumbling Cd must be assumed."
        ),
        "source": "SSTL Cube-Signal product page (sstl.co.uk); dims ESTIMATED (export-controlled)",
    },
}

_DEFAULT_PLATFORM = "aac_clyde_epic_6u"

# vendor-name fragment → form_factor → _PLATFORM_DB key
_VENDOR_FF_TO_KEY: dict[tuple[str, str], str] = {
    ("aac",       "6u"): "aac_clyde_epic_6u",
    ("aac",       "8u"): "aac_clyde_epic_6u",   # fallback — no 8U in DB
    ("endurosat", "6u"): "endurosat_8u",          # fallback
    ("endurosat", "8u"): "endurosat_8u",
    ("sstl",      "6u"): "sstl_cube_8u",          # fallback
    ("sstl",      "8u"): "sstl_cube_8u",
}


def platform_key_for(vendor: str, form_factor: str) -> str:
    """Return the _PLATFORM_DB key for a MISSION.yaml cubesat_platforms entry.

    Matches on lowercase vendor-name prefix and normalised form_factor.
    Falls back to ``_DEFAULT_PLATFORM`` if no match.
    """
    v = (vendor or "").lower()
    ff = (form_factor or "").lower().replace(" ", "")
    for (vfrag, ff_key), pk in _VENDOR_FF_TO_KEY.items():
        if v.startswith(vfrag) and ff == ff_key:
            return pk
    return _DEFAULT_PLATFORM


def get_platform_dims(platform_key: str | None) -> dict[str, Any]:
    """Return the platform spec dict for platform_key, or the default."""
    return _PLATFORM_DB.get(platform_key or _DEFAULT_PLATFORM,
                            _PLATFORM_DB[_DEFAULT_PLATFORM])


def is_passive_stability_applicable(platform_key: str | None) -> bool:
    """Return False if the platform geometry makes passive stability analysis meaningless."""
    p = _PLATFORM_DB.get(platform_key or _DEFAULT_PLATFORM, _PLATFORM_DB[_DEFAULT_PLATFORM])
    return bool(p.get("passive_stability_applicable", True))


def passive_stability_reason(platform_key: str | None) -> str | None:
    """Return the reason string if passive stability is not applicable, else None."""
    p = _PLATFORM_DB.get(platform_key or _DEFAULT_PLATFORM, _PLATFORM_DB[_DEFAULT_PLATFORM])
    if p.get("passive_stability_applicable", True):
        return None
    return p.get("passive_stability_reason", "Passive stability not applicable for this geometry.")
