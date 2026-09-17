from __future__ import annotations

from collections.abc import Callable

from analyses.types import AdcsResult

# Mode key validation (PHYS-33). Stage-Ride is spin-stabilised; Free-Flyer is 3-axis.
_VALID_MODES = ("spin", "3axis")


def select_adcs(mode: str, catalogue: list[dict[str, object]]) -> AdcsResult:
    """Select ADCS subsystem from catalogue by control mode. PHYS-33.

    Filters the passed-in catalogue (typically loaded from
    data/adcs_components.yaml in Phase 6) by mode key, selects the FIRST
    matching entry, and returns AdcsResult with the entry's mass / power /
    TRL fields populated.

    Catalogue entry schema (each dict in `catalogue`):
      - "mode" (str): "spin" | "3axis"
      - "mass_kg" (float)
      - "avg_power_W" (float)
      - "peak_power_W" (float)
      - "trl" (int)
      - "name" (str): component name

    DB/KB separation rule (PROJECT.md): this function MUST NOT open files.
    The caller (process/run.py) is responsible for loading YAML and
    passing the dict list as `catalogue`.

    Parameters
    ----------
    mode:
        Control mode key, "spin" (Stage-Ride) or "3axis" (Free-Flyer).
    catalogue:
        List of catalogue entries (loaded externally from
        data/adcs_components.yaml in Phase 6).

    Returns
    -------
    AdcsResult

    Raises
    ------
    ValueError
        If mode is not in _VALID_MODES, or if no catalogue entry matches.
    """
    if mode not in _VALID_MODES:
        raise ValueError(
            f"adcs.select_adcs: mode={mode!r} must be one of {_VALID_MODES}"
        )
    for entry in catalogue:
        entry_mode = entry.get("mode")
        if entry_mode == mode:
            return AdcsResult(
                mass_kg=float(entry.get("mass_kg", 0.0)),  # type: ignore[arg-type]
                avg_power_W=float(entry.get("avg_power_W", 0.0)),  # type: ignore[arg-type]
                peak_power_W=float(entry.get("peak_power_W", 0.0)),  # type: ignore[arg-type]
                trl=int(entry.get("trl", 0)),  # type: ignore[call-overload]
                component_name=str(entry.get("name", "unnamed")),
            )
    raise ValueError(
        f"adcs.select_adcs: no catalogue entry found for mode={mode!r} "
        f"(catalogue has {len(catalogue)} entries)"
    )


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "select_adcs": select_adcs,
}
