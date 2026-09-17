"""Canonical thermal analysis module (P44B).

Two-tier coexistence — Tier-1 fast equilibrium for MDA iteration,
Tier-3 full 30-node lumped conduction/radiation transient for
biology-compliance margin (per Thermal_model.md). This module is
the canonical home for both tiers; `analyses/structures/thermal_orbital.py`
is a deprecation shim re-exporting the Tier-1 surface from here.

Tier-1 callables (moved verbatim from analyses/structures/thermal_orbital.py
at P44B activation — algorithm and result type unchanged; legacy callers
unaffected):

  - orbital_thermal_balance(area_m2, absorptivity, emissivity,
        eclipse_fraction, ...) -> ThermalOrbitalResult
  - heater_power(T_min_K, T_eq_K, mass_kg, cp_J_kgK=900.0) -> float
  - thermal_control_mass(heater_power_W, radiator_area_m2) -> float

Tier-3 callables (P44B Bundle A — populated in subsequent steps):

  - compute_orbital_thermal(host_profile, node_params, coupling_params,
        operating_mode, temperature_limits_K, heater_setpoint_C, n_orbits,
        seed) -> LumpedThermalResult
  - compute_thermal_margin(node_params, coupling_params,
        temperature_limits_K, heater_power_budget_W, uncertainty_pct,
        conductance_variant) -> ThermalMarginResult

v4.0 promotion path: rename to `analyses/thermal/orbital_lumped.py` →
call inside `OnOrbit.evaluate()` after the power step → propagate
`ThermalState(t_sample_mean_C, heater_duty_fraction)` through
`core/state.py` → expand the node-30 boundary with
solar/albedo/Earth-IR from `attributes/environments/orbital.py`.
No physics rewrite required.

Named v4.0 carryover: migrate the 16 legacy callsites in
`process/mda_kernel.py`, `missions/segments/on_orbit.py`,
`analyses/structures/thermal_budget.py`, `process/run.py` from
`analyses.structures.thermal_orbital` to `analyses.thermal_orbital`
during the OnOrbit segment restructure. Simple import-path change,
no logic change, no test regression risk.
"""
from __future__ import annotations

import math
import time
import warnings
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import yaml

from analyses.astrodynamics.orbit import (
    eclipse_fraction as orbital_eclipse_fraction,
    orbital_period as orbital_period_result,
)
from analyses.thermal.thermal_fidelity import (
    THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX,
    THERMAL_FIDELITY_ASSERTED_PROFILE,
    thermal_fidelity_metadata,
)
from analyses.types import ThermalOrbitalResult
from schema.scenario_model import ScenarioFeature

# Canonical mode ordering — matches Thermal_model.md §Operating modes
# (HK / SCI-L / SCI-H / SAFE). Underscores in identifiers (SCI_L / SCI_H)
# because Python attribute names can't contain hyphens.
THERMAL_OPERATING_MODES: tuple[str, ...] = ("HK", "SCI_L", "SCI_H", "SAFE")

# Module constants (PHYS-35; moved verbatim from
# analyses/structures/thermal_orbital.py).
_STEFAN_BOLTZMANN = 5.67e-8         # W/(m^2 K^4) — same value as knowledge/thermal.py
_SOLAR_CONSTANT_W_M2 = 1361.0       # W/m^2 — AM0 at 1 AU (matches power.py / orbit.py)
_HEATER_MASS_PER_W = 0.2            # kg/W — first-order heater mass scaling
_RADIATOR_MASS_PER_M2 = 2.5         # kg/m^2 — first-order radiator areal density


def orbital_thermal_balance(
    area_m2: float,
    absorptivity: float,
    emissivity: float,
    eclipse_fraction: float,
    albedo_fraction: float = 0.3,
    ir_flux_W_m2: float = 228.0,  # noqa: N803  # W/m2 = Watts per square metre Earth IR flux
) -> ThermalOrbitalResult:
    """Orbital thermal balance — Stefan-Boltzmann equilibrium temperature. PHYS-35.

    Energy balance:
      Q_absorbed = solar(1 - eclipse_frac) + albedo + Earth_IR
                 = S0 * A * alpha * (1 - eclipse_frac)
                   + S0 * A * alpha * albedo_frac
                   + A * ir_flux
      Q_emitted  = epsilon * sigma * A * T_eq^4
      Setting Q_emitted = Q_absorbed and solving for T_eq:
      T_eq_K = ( Q_absorbed / (epsilon * sigma * A) ) ** 0.25

    Parameters
    ----------
    area_m2:
        Spacecraft external area, m^2 (> 0).
    absorptivity:
        Solar absorptivity (alpha), dimensionless [0, 1].
    emissivity:
        IR emissivity (epsilon), dimensionless (0, 1].
    eclipse_fraction:
        Orbit-average eclipse fraction [0, 1] (output of orbit.eclipse_fraction).
    albedo_fraction:
        Earth albedo coefficient (default 0.3 = 30% Earth average).
    ir_flux_W_m2:
        Earth outgoing IR flux at LEO altitude (default 228 W/m^2).

    Returns
    -------
    ThermalOrbitalResult
    """
    if area_m2 <= 0.0:
        raise ValueError(
            f"thermal_orbital.orbital_thermal_balance: area_m2 must be > 0 (got {area_m2})"
        )
    if emissivity <= 0.0:
        raise ValueError(
            f"thermal_orbital.orbital_thermal_balance: emissivity must be > 0 (got {emissivity})"
        )

    Q_solar_W = _SOLAR_CONSTANT_W_M2 * area_m2 * absorptivity * (1.0 - eclipse_fraction)  # noqa: N806  # Q = heat symbol; W = Watts
    Q_albedo_W = _SOLAR_CONSTANT_W_M2 * area_m2 * absorptivity * albedo_fraction  # noqa: N806  # Q = heat symbol; W = Watts
    Q_ir_W = area_m2 * ir_flux_W_m2  # noqa: N806  # Q = heat symbol; W = Watts
    Q_absorbed_W = Q_solar_W + Q_albedo_W + Q_ir_W  # noqa: N806  # W = Watts

    T_eq_K = math.pow(Q_absorbed_W / (emissivity * _STEFAN_BOLTZMANN * area_m2), 0.25)  # noqa: N806  # T = temperature symbol; K = Kelvin

    return ThermalOrbitalResult(
        equilibrium_T_K=T_eq_K,
        q_absorbed_W=Q_absorbed_W,
        q_emitted_W=Q_absorbed_W,  # equilibrium: emitted == absorbed
        heater_power_W=0.0,
        thermal_ctrl_mass_kg=0.0,
    )


def heater_power(
    T_min_K: float,  # noqa: N803  # T = temperature symbol; K = Kelvin
    T_eq_K: float,  # noqa: N803  # T = temperature symbol; K = Kelvin
    mass_kg: float,
    cp_J_kgK: float = 900.0,  # noqa: N803  # J/(kg K) = specific heat capacity
) -> float:
    """Heater power required to maintain T_min when T_eq < T_min. PHYS-35.

    First-order: heat capacity model over a 1-hour orbit-time scale:
        heat_to_supply_J = mass_kg * cp_J_kgK * max(0, T_min_K - T_eq_K)
        heater_power_W   = heat_to_supply_J / 3600.0

    Returns 0.0 when T_eq_K >= T_min_K (no heating needed).

    Parameters
    ----------
    T_min_K:
        Minimum allowed temperature setpoint, K.
    T_eq_K:
        Equilibrium temperature from orbital_thermal_balance(), K.
    mass_kg:
        Spacecraft mass, kg.
    cp_J_kgK:
        Specific heat capacity (default 900 J/(kg*K) — aluminium-dominated structure).

    Returns
    -------
    float
        Required heater power, W (>= 0).
    """
    if T_eq_K >= T_min_K:
        return 0.0
    delta_T_K = T_min_K - T_eq_K  # noqa: N806  # T = temperature symbol; K = Kelvin
    heat_to_supply_J = mass_kg * cp_J_kgK * delta_T_K  # noqa: N806  # J = Joules
    return heat_to_supply_J / 3600.0


def thermal_control_mass(heater_power_W: float, radiator_area_m2: float) -> float:  # noqa: N803  # W = Watts power unit
    """First-order thermal-control hardware mass estimate. PHYS-35.

    mass_kg = 0.2 * heater_power_W + 2.5 * radiator_area_m2

    Parameters
    ----------
    heater_power_W:
        Total heater power, W (>= 0).
    radiator_area_m2:
        Total radiator area, m^2 (>= 0).

    Returns
    -------
    float
        Thermal control hardware mass, kg.
    """
    return _HEATER_MASS_PER_W * max(0.0, heater_power_W) + _RADIATOR_MASS_PER_M2 * max(0.0, radiator_area_m2)


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "orbital_thermal_balance": orbital_thermal_balance,
    "heater_power": heater_power,
    "thermal_control_mass": thermal_control_mass,
    # P44B Bundle A step 2+: compute_orbital_thermal, compute_thermal_margin
}


# ──────────────────────────────────────────────────────────────────────
# P44B Bundle A step 2 — ODE integrator core (private)
# ──────────────────────────────────────────────────────────────────────
# Two-pass scipy.integrate.solve_ivp with RK45 → Radau auto-fallback
# per the F6 stiffness mitigation locked at P44B activation. The
# 30-node lumped network's conductance spread (0.001–5 W/K from the
# Thermal_model.md §Coupling table) creates Jacobian stiffness ratios
# that RK45 (explicit) cannot resolve at the insulation paths
# (e.g. nodes 25→26 at g=0.001 W/K). Radau (implicit) handles these
# gracefully but is ~5× slower per step on well-conditioned problems.
#
# Radiation is LINEARISED per the implementation-plan commitment +
# user advisory at step 2 authorisation: the coupling YAMLs provide
# pre-linearised effective conductances (g_nominal = ε_eff·σ·A·4·T_ref³),
# so radiation terms enter the energy balance identically to conduction
# terms — `Q_rad = G_rad_linear × (T_j - T_i)`. This keeps the ODE
# semi-linear and isolates conductance-spread stiffness from
# nonlinear-radiation stiffness in the stiffness characterisation tests.


class _IntegrationResult(NamedTuple):
    """Private return shape for `_integrate_lumped_ode`. The public
    `LumpedThermalResult` dataclass (P44B step 4) wraps this output
    along with case metadata, biology-compliance flags, and band data.

    ``rk45_completed = False`` means EITHER (a) ``force_radau=True``
    skipped RK45, OR (b) RK45's first pass failed with
    ``sol.success=False``, OR (c) RK45 succeeded but thrashed past
    ``rk45_max_nfev`` and the fallback path was taken anyway. The
    ``rk45_message`` field disambiguates (a)/(b)/(c).

    ``dense_sol`` is the scipy ``OdeSolution`` interpolant when the
    caller requested ``dense_output=True``, else ``None``. The step-5
    cyclic-attenuation test uses this to evaluate the trajectory on a
    custom analysis grid finer than the production output grid —
    Radau's adaptive stepping is optimised for stability, not for
    temporal resolution, so argmax on a coarse t_eval grid would
    produce noisy peak-time measurements."""

    t_s: np.ndarray            # shape (n_t,)
    T_K: np.ndarray            # shape (n_dynamic, n_t)
    method_used: str           # "RK45" or "Radau"
    rk45_completed: bool       # did RK45 succeed AND stay under nfev cap?
    rk45_message: str          # disambiguates skip vs failure vs thrash
    dense_sol: Any | None      # OdeSolution interpolant, or None


def _integrate_lumped_ode(
    rhs: Callable[[float, np.ndarray], np.ndarray],
    T_init_K: np.ndarray,  # noqa: N803  # T = temperature symbol; K = Kelvin
    t_span_s: tuple[float, float],
    *,
    rk45_max_step_s: float = 50_000.0,
    rk45_max_nfev: int | None = None,
    force_radau: bool = False,
    rtol: float = 1e-6,
    atol: float = 1e-3,
    t_eval_s: np.ndarray | None = None,
    dense_output: bool = False,
) -> _IntegrationResult:
    """Two-pass ODE integration with RK45 → Radau auto-fallback.

    Tries RK45 first (fast on well-conditioned problems); falls back
    to Radau (implicit, stiff-stable) when RK45 either (a) returns
    ``sol.success = False`` (scipy hit the step-size floor), or
    (b) thrashes past ``rk45_max_nfev`` (scipy succeeded but with
    a function-evaluation count that would burn the 30s wall-clock
    budget on a 30-node network). The ``force_radau`` short-circuit
    skips RK45 entirely — used by ``compute_thermal_margin`` (P44B
    step 4) after a Jacobian eigenvalue pre-check confirms the
    network is stiff, so the 9-case loop doesn't pay the RK45 burn
    9 times over.

    Parameters
    ----------
    rhs:
        Right-hand side ``rhs(t, T) -> dT/dt``. Caller composes the
        boundary-temperature coupling and internal-power loads inside
        this closure.
    T_init_K:
        Initial temperatures, shape (n_dynamic,).
    t_span_s:
        ``(t_start, t_end)`` in seconds.
    rk45_max_step_s:
        Maximum allowed RK45 step size in seconds. Default 50 000.0
        is large enough to be effectively unlimited for typical cases
        but bounds pathological step-skipping on stiff problems.
    rk45_max_nfev:
        Iteration-count thrashing cap. ``None`` → derive as
        ``len(T_init_K) * 8_000`` (calibrated against the 30-node
        wall-clock budget: per-evaluation cost scales linearly with
        coupling count, so the n-derived default keeps the worst-case
        burn under ~25 s before fallback fires). For the 30-node
        network this is 240_000 evaluations; for the 2-dynamic-node
        step-2 stiffness fixture it is 16_000.
    force_radau:
        Skip RK45 entirely and use Radau from the start. ``True`` is
        the intended call site for ``compute_thermal_margin``'s
        9-case loop after the pre-check has confirmed stiffness.
    rtol, atol:
        scipy.solve_ivp relative / absolute tolerances. Defaults sized
        for the 0.1 K regression tolerance on the biology-compliance
        quantity ``t_sample_mean_K``.
    t_eval_s:
        Optional explicit time-grid for the result. When None, scipy
        chooses adaptive output points.

    Returns
    -------
    _IntegrationResult
        Five-tuple ``(t_s, T_K, method_used, rk45_completed,
        rk45_message)`` — see the namedtuple docstring. ``method_used``
        is "RK45" when the first pass succeeded under the nfev cap;
        "Radau" when it fell back or was forced. ``T_K`` has shape
        (n_dynamic, n_t).

    Raises
    ------
    RuntimeError
        If Radau also fails to converge after RK45 falls back (genuinely
        pathological input — should not happen for any well-posed thermal
        network).
    """
    # Lazy import (scipy is not imported at module-load time so the
    # canonical module's Tier-1 callables — used by the MDA inner loop
    # via the shim — never pay the scipy import cost).
    from scipy.integrate import solve_ivp

    n_dynamic = len(T_init_K)
    nfev_cap = rk45_max_nfev if rk45_max_nfev is not None else n_dynamic * 8_000

    if force_radau:
        sol_radau = solve_ivp(
            rhs, t_span_s, T_init_K,
            method="Radau", rtol=rtol, atol=atol,
            t_eval=t_eval_s, dense_output=dense_output,
        )
        if not sol_radau.success:
            raise RuntimeError(
                f"_integrate_lumped_ode: force_radau=True and Radau failed. "
                f"Radau message: {sol_radau.message!r}."
            )
        return _IntegrationResult(
            t_s=sol_radau.t,
            T_K=sol_radau.y,
            method_used="Radau",
            rk45_completed=False,
            rk45_message="skipped (force_radau=True)",
            dense_sol=sol_radau.sol if dense_output else None,
        )

    sol_rk45 = solve_ivp(
        rhs, t_span_s, T_init_K,
        method="RK45", max_step=rk45_max_step_s,
        rtol=rtol, atol=atol,
        t_eval=t_eval_s, dense_output=dense_output,
    )

    # F6 fallback condition: failure OR thrashing
    rk45_thrashed = sol_rk45.success and sol_rk45.nfev > nfev_cap
    if sol_rk45.success and not rk45_thrashed:
        return _IntegrationResult(
            t_s=sol_rk45.t,
            T_K=sol_rk45.y,
            method_used="RK45",
            rk45_completed=True,
            rk45_message="",
            dense_sol=sol_rk45.sol if dense_output else None,
        )

    rk45_reason = (
        f"thrashed (nfev={sol_rk45.nfev} > cap={nfev_cap})"
        if rk45_thrashed
        else f"failed: {sol_rk45.message}"
    )

    sol_radau = solve_ivp(
        rhs, t_span_s, T_init_K,
        method="Radau", rtol=rtol, atol=atol,
        t_eval=t_eval_s, dense_output=dense_output,
    )

    if not sol_radau.success:
        raise RuntimeError(
            f"_integrate_lumped_ode: both RK45 and Radau failed. "
            f"RK45 reason: {rk45_reason}. "
            f"Radau message: {sol_radau.message!r}."
        )

    return _IntegrationResult(
        t_s=sol_radau.t,
        T_K=sol_radau.y,
        method_used="Radau",
        rk45_completed=False,
        rk45_message=rk45_reason,
        dense_sol=sol_radau.sol if dense_output else None,
    )


# ──────────────────────────────────────────────────────────────────────
# P44B Bundle A step 3 — catalogue dataclasses + YAML loaders
# ──────────────────────────────────────────────────────────────────────
# Schema decisions locked at step 3 activation:
#
#   - ModePower captures the per-mode internal-power dispatch with a
#     MANDATORY `power_source` annotation. The annotation names the
#     resolution of the Thermal_model.md §Operating modes ambiguities
#     ("low", "at nominal cadence", "max duty", "periodic") to specific
#     numeric values. This is the cp_source discipline (D6) applied to
#     power: future reviewers must be able to tell whether 0.2 W in HK
#     on node 17 came from a measurement, a spec, or an engineering
#     interpretation. No silent conventions.
#
#   - NodeParams.internal_power_W_per_mode is `tuple[ModePower, ...]`,
#     NOT a dict — a plain dict is mutable and breaks the
#     `@dataclass(frozen=True)` contract. Lookup uses
#     `NodeParams.power_W_in_mode(mode_name)`.
#
#   - cp_J_per_kgK is `float | None`. None is reserved for node 30
#     (boundary sentinel: fixed-temperature boundary, no thermal
#     capacitance, excluded from ODE state vector).
#
#   - CouplingEntry: g_low_W_per_K and g_high_W_per_K are `float | None`.
#     None for radiation entries (no conductance variant for radiation
#     per step-2 user advisory — `conductance_variant` only applies to
#     solid-contact conduction bonds). The loader ENFORCES the invariant
#     (radiation entries must not declare g_low/g_high; conduction entries
#     must declare both).
#
#   - The schema YAML lives at:
#       data/catalogue/thermal/node_params_m1.yaml
#       data/catalogue/thermal/coupling_params_m1.yaml
#     Both flagged `assumption_class: "first_pass_scoping"` pending
#     breadboard correlation.


@dataclass(frozen=True)
class ModePower:
    """Per-mode internal-power dispatch entry. Carries the value plus
    a mandatory `power_source` annotation naming the resolution of
    Thermal_model.md §Operating modes ambiguities."""

    mode: str            # one of THERMAL_OPERATING_MODES
    value_W: float       # noqa: N815  # W = Watts power unit
    power_source: str    # provenance/interpretation note (non-empty)


@dataclass(frozen=True)
class NodeParams:
    """Per-node thermal parameters loaded from
    data/catalogue/thermal/node_params_m1.yaml."""

    id: int
    name: str
    physical_representation: str
    mass_kg: float
    area_m2: float
    emissivity: float
    cp_J_per_kgK: float | None  # noqa: N815  # J/(kg K); None for boundary node 30
    cp_source: str
    internal_power_W_per_mode: tuple[ModePower, ...]  # noqa: N815  # W = Watts
    assumption_class: str  # e.g. "first_pass_scoping"

    def power_W_in_mode(self, mode: str) -> float:  # noqa: N802  # W = Watts power unit
        """Return the internal power (W) for this node in the given
        operating mode. Raises ValueError if the mode is not declared."""
        for mp in self.internal_power_W_per_mode:
            if mp.mode == mode:
                return mp.value_W
        declared = tuple(mp.mode for mp in self.internal_power_W_per_mode)
        raise ValueError(
            f"Node {self.id} ({self.name!r}): mode {mode!r} not declared. "
            f"Declared modes: {declared}."
        )


@dataclass(frozen=True)
class NodeSet:
    """Container for all 30 nodes. `n_dynamic` excludes boundary
    sentinels (nodes with cp_J_per_kgK = None)."""

    nodes: tuple[NodeParams, ...]

    @property
    def n_total(self) -> int:
        return len(self.nodes)

    @property
    def n_dynamic(self) -> int:
        return sum(1 for n in self.nodes if n.cp_J_per_kgK is not None)

    @property
    def dynamic_nodes(self) -> tuple[NodeParams, ...]:
        return tuple(n for n in self.nodes if n.cp_J_per_kgK is not None)

    @property
    def boundary_nodes(self) -> tuple[NodeParams, ...]:
        return tuple(n for n in self.nodes if n.cp_J_per_kgK is None)

    def by_id(self, node_id: int) -> NodeParams:
        for n in self.nodes:
            if n.id == node_id:
                return n
        raise KeyError(f"Node {node_id} not found in NodeSet")


@dataclass(frozen=True)
class CouplingEntry:
    """A single coupling between two nodes. `coupling_type` is
    "conduction" (with mandatory low/nominal/high triple) or
    "radiation" (nominal only — radiation linearised at the catalogue
    reference temperature; see step-2 user advisory)."""

    from_node: int
    to_node: int
    coupling_type: str  # "conduction" or "radiation"
    g_nominal_W_per_K: float  # noqa: N815  # W/K = thermal conductance
    g_low_W_per_K: float | None  # noqa: N815  # None for radiation
    g_high_W_per_K: float | None  # noqa: N815  # None for radiation
    rationale: str

    def g_for_variant(self, variant: str) -> float:
        """Return the conductance for the requested variant.

        Radiation entries always return ``g_nominal_W_per_K`` regardless
        of variant — the `conductance_variant` parameter on
        `compute_thermal_margin` only applies to solid-contact
        conduction bonds (per step-2 user advisory)."""
        if self.coupling_type == "radiation" or variant == "nominal":
            return self.g_nominal_W_per_K
        if variant == "low":
            assert self.g_low_W_per_K is not None, (
                f"Conduction entry {self.from_node}→{self.to_node} missing g_low"
            )
            return self.g_low_W_per_K
        if variant == "high":
            assert self.g_high_W_per_K is not None, (
                f"Conduction entry {self.from_node}→{self.to_node} missing g_high"
            )
            return self.g_high_W_per_K
        raise ValueError(
            f"Unknown conductance variant {variant!r}; "
            f"expected one of: 'nominal', 'low', 'high'."
        )


@dataclass(frozen=True)
class CouplingSet:
    """Container for all couplings between nodes. The CSV-sourced
    M1 catalogue has 35 conduction + 10 radiation = 45 entries."""

    entries: tuple[CouplingEntry, ...]

    @property
    def conduction_entries(self) -> tuple[CouplingEntry, ...]:
        return tuple(e for e in self.entries if e.coupling_type == "conduction")

    @property
    def radiation_entries(self) -> tuple[CouplingEntry, ...]:
        return tuple(e for e in self.entries if e.coupling_type == "radiation")


def _parse_mode_power(mode: str, raw: dict) -> ModePower:
    if not isinstance(raw, dict):
        raise ValueError(
            f"Mode {mode!r}: expected mapping with value_W + power_source; "
            f"got {type(raw).__name__}."
        )
    if "value_W" not in raw or "power_source" not in raw:
        raise ValueError(
            f"Mode {mode!r}: missing required keys. "
            f"Required: value_W, power_source. Got: {list(raw.keys())}."
        )
    power_source = raw["power_source"]
    if not isinstance(power_source, str) or not power_source.strip():
        raise ValueError(
            f"Mode {mode!r}: power_source must be non-empty string."
        )
    return ModePower(
        mode=mode,
        value_W=float(raw["value_W"]),
        power_source=power_source,
    )


def _parse_node(raw: dict, default_assumption_class: str) -> NodeParams:
    required = {
        "id", "name", "physical_representation", "mass_kg", "area_m2",
        "emissivity", "cp_J_per_kgK", "cp_source",
        "internal_power_W_per_mode",
    }
    missing = required - set(raw.keys())
    if missing:
        raise ValueError(
            f"Node {raw.get('id', '?')}: missing required keys {sorted(missing)}."
        )

    mode_dict = raw["internal_power_W_per_mode"]
    if set(mode_dict.keys()) != set(THERMAL_OPERATING_MODES):
        raise ValueError(
            f"Node {raw['id']}: internal_power_W_per_mode must declare all "
            f"4 modes ({THERMAL_OPERATING_MODES}); got {list(mode_dict.keys())}."
        )
    mode_entries = tuple(
        _parse_mode_power(mode, mode_dict[mode])
        for mode in THERMAL_OPERATING_MODES
    )

    cp = raw["cp_J_per_kgK"]
    cp_value: float | None = None if cp is None else float(cp)

    return NodeParams(
        id=int(raw["id"]),
        name=str(raw["name"]),
        physical_representation=str(raw["physical_representation"]),
        mass_kg=float(raw["mass_kg"]),
        area_m2=float(raw["area_m2"]),
        emissivity=float(raw["emissivity"]),
        cp_J_per_kgK=cp_value,
        cp_source=str(raw["cp_source"]),
        internal_power_W_per_mode=mode_entries,
        assumption_class=str(raw.get("assumption_class", default_assumption_class)),
    )


def _parse_coupling(raw: dict) -> CouplingEntry:
    required_base = {"from", "to", "coupling_type", "g_nominal_W_per_K"}
    missing = required_base - set(raw.keys())
    if missing:
        raise ValueError(
            f"Coupling {raw.get('from', '?')}→{raw.get('to', '?')}: "
            f"missing required keys {sorted(missing)}."
        )
    coupling_type = str(raw["coupling_type"])
    if coupling_type not in ("conduction", "radiation"):
        raise ValueError(
            f"Coupling {raw['from']}→{raw['to']}: unknown coupling_type "
            f"{coupling_type!r}; expected 'conduction' or 'radiation'."
        )

    if coupling_type == "radiation":
        # Step-3 schema invariant: radiation entries must NOT declare
        # g_low_W_per_K or g_high_W_per_K (linearised at catalogue
        # reference temperature; no conductance variant).
        if "g_low_W_per_K" in raw or "g_high_W_per_K" in raw:
            raise ValueError(
                f"Radiation coupling {raw['from']}→{raw['to']}: must NOT "
                f"declare g_low_W_per_K / g_high_W_per_K. Radiation has "
                f"no conductance variant (step-2 user advisory)."
            )
        g_low: float | None = None
        g_high: float | None = None
    else:  # conduction
        if "g_low_W_per_K" not in raw or "g_high_W_per_K" not in raw:
            raise ValueError(
                f"Conduction coupling {raw['from']}→{raw['to']}: must "
                f"declare g_low_W_per_K AND g_high_W_per_K."
            )
        g_low = float(raw["g_low_W_per_K"])
        g_high = float(raw["g_high_W_per_K"])

    return CouplingEntry(
        from_node=int(raw["from"]),
        to_node=int(raw["to"]),
        coupling_type=coupling_type,
        g_nominal_W_per_K=float(raw["g_nominal_W_per_K"]),
        g_low_W_per_K=g_low,
        g_high_W_per_K=g_high,
        rationale=str(raw.get("rationale", "")),
    )


def load_node_params(yaml_path: str | Path) -> NodeSet:
    """Load the 30-node catalogue from
    `data/catalogue/thermal/node_params_m1.yaml` (or an alternative
    path for testing). Returns a frozen NodeSet."""
    path = Path(yaml_path)
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict) or "nodes" not in raw:
        raise ValueError(
            f"{path}: root must be a mapping with 'nodes' key; "
            f"got {type(raw).__name__}."
        )
    default_assumption_class = (
        raw.get("metadata", {}).get("assumption_class", "first_pass_scoping")
    )
    nodes = tuple(
        _parse_node(node_raw, default_assumption_class)
        for node_raw in raw["nodes"]
    )
    return NodeSet(nodes=nodes)


def load_coupling_params(yaml_path: str | Path) -> CouplingSet:
    """Load the coupling table from
    `data/catalogue/thermal/coupling_params_m1.yaml` (or an alternative
    path for testing). Returns a frozen CouplingSet."""
    path = Path(yaml_path)
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict) or "couplings" not in raw:
        raise ValueError(
            f"{path}: root must be a mapping with 'couplings' key; "
            f"got {type(raw).__name__}."
        )
    entries = tuple(_parse_coupling(c) for c in raw["couplings"])
    return CouplingSet(entries=entries)


# ──────────────────────────────────────────────────────────────────────
# P44B Bundle A step 4a — single-case driver (compute_orbital_thermal)
# ──────────────────────────────────────────────────────────────────────
#
# Design decisions locked at step 4a authorisation:
#
#   - Bang-bang heater control implemented via Option X (sigmoid
#     approximation). The hard switch `heater_on = T_control < setpoint - 0.5`
#     is a discontinuous RHS that creates Jacobian non-existence at the
#     setpoint — RK45 and Radau both thrash on this even when stiffness
#     is otherwise low. Sigmoid replacement:
#
#         heater_frac(T) = 1 / (1 + exp((T - setpoint) / bandwidth_K))
#
#     With `bandwidth_K = 0.05` the maximum control-transition error is
#     0.025 K (well inside the 0.1 K regression tolerance on
#     t_sample_mean_K). The RHS is C∞ smooth, the Jacobian exists
#     everywhere, and `heater_duty_fraction` is simply
#     `trapezoid(heater_frac, t) / t_total` — no scipy events, no
#     state-machine restart loop. Flagged in LumpedThermalResult as
#     `assumption_class = "phase_a_control_approximation"`.
#
#   - Radiation linearised at the catalogue reference temperature.
#     CouplingEntry.g_for_variant returns g_nominal for radiation
#     entries regardless of conductance_variant — no variant for
#     radiation per step-2 user advisory.
#
#   - force_radau is a parameter on compute_orbital_thermal (no
#     internal stiffness logic). The 30-node network's stiffness ratio
#     ≈ 2000 is detected by compute_thermal_margin's Jacobian pre-check
#     (step 4b) which then passes force_radau=True to every per-case
#     call. Callers using compute_orbital_thermal standalone must
#     decide for themselves.
#
#   - Control variable is the sample mean (T_1 + T_2)/2 — the biology
#     compliance quantity. In real hardware the controller measures
#     node 7 (sensor mount) and lags the sample by O(seconds); at
#     Phase A fidelity that lag is below the 0.1 K regression tolerance
#     and the simpler control closure is the right choice.
#
#   - Single mode per case. The §Operating modes table allows
#     time-varying modes within an orbit ("10 min SCI-H, 20 min SCI-L,
#     60 min HK"), but at Phase A the per-mode dispatch is invariant
#     over the integration window. For mixed-mode cyclic cases X1/X2/X3,
#     a representative single mode is chosen and recorded in the case
#     definition.


_BIOLOGY_SETPOINT_K = 310.15  # 37°C — Lumai Gen-1 biology compliance setpoint


@dataclass(frozen=True)
class HostProfile:
    """Time-varying host-boundary temperature spec for node 30.

    Sinusoidal cycle (continuous, ODE-friendly) approximating the
    Thermal_model.md square-wave host cycle. Constant for steady cases
    (`amplitude_K = 0.0`)."""

    mean_K: float
    amplitude_K: float = 0.0  # noqa: N815  # K = Kelvin temperature unit
    period_s: float = 0.0  # 0 ignored when amplitude_K=0

    def T_K(self, t: float) -> float:  # noqa: N802  # T = temperature symbol
        if self.amplitude_K == 0.0:
            return self.mean_K
        return self.mean_K + self.amplitude_K * math.sin(2 * math.pi * t / self.period_s)


@dataclass(frozen=True)
class HostBoundaryOptics:
    """Optical/thermal parameters for analytic host-boundary derivation."""

    area_m2: float = 0.03
    radiator_area_m2: float = 0.01
    absorptivity: float = 0.75
    emissivity: float = 0.85
    albedo_fraction: float = 0.3
    ir_flux_W_m2: float = 228.0  # noqa: N815
    nadir_projected_area_factor: float = 1.0 / math.pi


BOUNDARY_PROVIDER_HOST_REGULATED = "host_regulated"
BOUNDARY_PROVIDER_FREE_SURFACE_FLUX = "free_surface_flux"
BOUNDARY_PROVIDER_PROVIDER_SUPPLIED = "provider_supplied"
BOUNDARY_PROVIDER_AEROHEATING = "aeroheating"

BOUNDARY_PROVIDER_KINDS = (
    BOUNDARY_PROVIDER_HOST_REGULATED,
    BOUNDARY_PROVIDER_FREE_SURFACE_FLUX,
    BOUNDARY_PROVIDER_PROVIDER_SUPPLIED,
    BOUNDARY_PROVIDER_AEROHEATING,
)


def resolve_provider_kind(*, features: frozenset[ScenarioFeature], phase: str | None) -> str:
    normalized_phase = str(phase or "on_orbit").strip().lower()

    if normalized_phase in {"entry", "free_flight", "destructive_entry", "recovery"}:
        return BOUNDARY_PROVIDER_AEROHEATING
    if normalized_phase in {"attached", "ride", "carrier_attached"}:
        return BOUNDARY_PROVIDER_PROVIDER_SUPPLIED
    if ScenarioFeature.uses_provider_supplied_service in features:
        return BOUNDARY_PROVIDER_PROVIDER_SUPPLIED
    if ScenarioFeature.uses_host_regulated_thermal in features:
        return BOUNDARY_PROVIDER_HOST_REGULATED
    if ScenarioFeature.uses_free_surface_thermal in features:
        return BOUNDARY_PROVIDER_FREE_SURFACE_FLUX
    return BOUNDARY_PROVIDER_FREE_SURFACE_FLUX


@dataclass(frozen=True)
class ResolvedHostBoundary:
    """Boundary profile plus driver metadata emitted for case presentation."""

    host_profile: HostProfile
    host_profile_source: str
    provider_kind: str | None = None
    boundary_source: str | None = None
    host_authority_state: str | None = None
    beta_deg: float | None = None
    attitude: str | None = None
    eclipse_fraction: float | None = None
    host_eq_sunlit_K: float | None = None  # noqa: N815
    host_eq_eclipse_K: float | None = None  # noqa: N815


def _beta_bounds_from_inclination_deg(inclination_deg: float) -> tuple[float, float, float]:
    inc_abs = abs(float(inclination_deg))
    beta_hot = max(0.0, min(89.0, inc_abs + 23.4))
    beta_cold = max(0.0, min(beta_hot, min(12.0, beta_hot * 0.25)))
    beta_mid = max(beta_cold, min(beta_hot, 0.5 * (beta_hot + beta_cold)))
    return (beta_cold, beta_mid, beta_hot)


def _default_case_attitude(case_id: str) -> str:
    normalized = case_id.strip().upper()
    if normalized.endswith("_SAFE_HOLD"):
        normalized = normalized.removesuffix("_SAFE_HOLD")
    if normalized in {"H1", "H2", "X3"}:
        return "sun_pointing"
    return "nadir"


def _default_case_beta_regime(case_id: str) -> str:
    normalized = case_id.strip().upper()
    if normalized.endswith("_SAFE_HOLD"):
        normalized = normalized.removesuffix("_SAFE_HOLD")
    if normalized in {"H1", "H2", "X3"}:
        return "hot"
    if normalized in {"C1", "C2", "X2", "D2"}:
        return "cold"
    return "mid"


class HostBoundaryProvider:
    """Resolve host-boundary profiles for each thermal case by fidelity rung."""

    def __init__(
        self,
        fidelity_method: str,
        *,
        optics: HostBoundaryOptics | None = None,
        beta_override_deg: float | None = None,
        features: frozenset[ScenarioFeature] = frozenset(),
        host_interface_min_K: float | None = None,  # noqa: N803
        host_interface_max_K: float | None = None,  # noqa: N803
    ) -> None:
        self.fidelity_method = str(fidelity_method or THERMAL_FIDELITY_ASSERTED_PROFILE)
        self.optics = optics or HostBoundaryOptics()
        self.beta_override_deg = beta_override_deg
        self.features = features
        self.host_interface_min_K = host_interface_min_K
        self.host_interface_max_K = host_interface_max_K

    def boundary_for(
        self,
        case: "StandardCase",
        *,
        orbit_altitude_km: float,
        inclination_deg: float,
        attitude: str | None = None,
        phase: str | None = None,
        provider_kind: str | None = None,
    ) -> ResolvedHostBoundary:
        if self.fidelity_method != THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX:
            return ResolvedHostBoundary(
                host_profile=case.host_profile,
                host_profile_source="asserted_profile",
                provider_kind=None,
                boundary_source="asserted_profile",
                host_authority_state=None,
                beta_deg=case.beta_deg,
                attitude=case.attitude or attitude or _default_case_attitude(case.case_id),
                eclipse_fraction=case.eclipse_fraction,
                host_eq_sunlit_K=case.host_eq_sunlit_K,
                host_eq_eclipse_K=case.host_eq_eclipse_K,
            )

        normalized_phase = (
            str(phase).strip().lower()
            if isinstance(phase, str) and phase.strip()
            else str(getattr(case, "phase", "on_orbit")).strip().lower()
            if isinstance(getattr(case, "phase", None), str) and str(getattr(case, "phase", "")).strip()
            else "on_orbit"
        )
        resolved_provider_kind = (
            str(provider_kind).strip().lower()
            if isinstance(provider_kind, str) and provider_kind.strip()
            else str(getattr(case, "provider_kind", "")).strip().lower()
            if isinstance(getattr(case, "provider_kind", None), str)
            and str(getattr(case, "provider_kind", "")).strip()
            else resolve_provider_kind(
                features=self.features,
                phase=normalized_phase,
            )
        )
        if resolved_provider_kind not in BOUNDARY_PROVIDER_KINDS:
            resolved_provider_kind = BOUNDARY_PROVIDER_FREE_SURFACE_FLUX

        if resolved_provider_kind == BOUNDARY_PROVIDER_HOST_REGULATED:
            return self._host_regulated_boundary(
                case=case,
                orbit_altitude_km=orbit_altitude_km,
                inclination_deg=inclination_deg,
                attitude=attitude,
            )
        if resolved_provider_kind == BOUNDARY_PROVIDER_FREE_SURFACE_FLUX:
            return self._free_surface_flux_boundary(
                case=case,
                orbit_altitude_km=orbit_altitude_km,
                inclination_deg=inclination_deg,
                attitude=attitude,
            )
        if resolved_provider_kind == BOUNDARY_PROVIDER_PROVIDER_SUPPLIED:
            return ResolvedHostBoundary(
                host_profile=case.host_profile,
                host_profile_source="asserted_profile",
                provider_kind=BOUNDARY_PROVIDER_PROVIDER_SUPPLIED,
                boundary_source="provider_supplied_stub",
                host_authority_state="open",
                beta_deg=case.beta_deg,
                attitude=case.attitude or attitude or _default_case_attitude(case.case_id),
                eclipse_fraction=case.eclipse_fraction,
                host_eq_sunlit_K=case.host_eq_sunlit_K,
                host_eq_eclipse_K=case.host_eq_eclipse_K,
            )
        return ResolvedHostBoundary(
            host_profile=case.host_profile,
            host_profile_source="asserted_profile",
            provider_kind=BOUNDARY_PROVIDER_AEROHEATING,
            boundary_source="aeroheating_stub",
            host_authority_state="open",
            beta_deg=case.beta_deg,
            attitude=case.attitude or attitude or _default_case_attitude(case.case_id),
            eclipse_fraction=case.eclipse_fraction,
            host_eq_sunlit_K=case.host_eq_sunlit_K,
            host_eq_eclipse_K=case.host_eq_eclipse_K,
        )

    def _resolve_attitude(self, *, case: "StandardCase", attitude: str | None) -> str:
        attitude_value = (
            str(attitude).strip().lower()
            if isinstance(attitude, str) and attitude.strip()
            else str(case.attitude).strip().lower()
            if isinstance(case.attitude, str) and case.attitude.strip()
            else _default_case_attitude(case.case_id)
        )
        if attitude_value not in {"nadir", "sun_pointing"}:
            return _default_case_attitude(case.case_id)
        return attitude_value

    def _resolve_beta_deg(self, *, case: "StandardCase", inclination_deg: float) -> float:
        beta_cold, beta_mid, beta_hot = _beta_bounds_from_inclination_deg(inclination_deg)
        if self.beta_override_deg is not None:
            return float(self.beta_override_deg)
        if case.beta_deg is not None:
            return float(case.beta_deg)
        regime = _default_case_beta_regime(case.case_id)
        if regime == "hot":
            return float(beta_hot)
        if regime == "cold":
            return float(beta_cold)
        return float(beta_mid)

    def _equilibrium_temperature(
        self,
        *,
        absorb_area_m2: float,
        emission_area_m2: float,
        absorptivity: float,
        emissivity: float,
        eclipse_fraction: float,
        albedo_fraction: float,
        ir_flux_W_m2: float,  # noqa: N803
    ) -> float:
        q_solar_w = _SOLAR_CONSTANT_W_M2 * absorb_area_m2 * absorptivity * (1.0 - eclipse_fraction)
        q_albedo_w = _SOLAR_CONSTANT_W_M2 * absorb_area_m2 * absorptivity * albedo_fraction
        q_ir_w = absorb_area_m2 * ir_flux_W_m2
        q_absorbed_w = q_solar_w + q_albedo_w + q_ir_w
        denom = max(emissivity * _STEFAN_BOLTZMANN * max(emission_area_m2, 1e-9), 1e-12)
        return float(math.pow(max(q_absorbed_w, 0.0) / denom, 0.25))

    def _derive_free_surface_profile(
        self,
        *,
        case: "StandardCase",
        orbit_altitude_km: float,
        inclination_deg: float,
        attitude: str | None,
    ) -> tuple[HostProfile, float, str, float, float, float]:
        attitude_value = self._resolve_attitude(case=case, attitude=attitude)
        beta_deg = self._resolve_beta_deg(case=case, inclination_deg=inclination_deg)
        eclipse = float(orbital_eclipse_fraction(float(orbit_altitude_km), float(beta_deg)))
        solar_absorb_factor = 1.0 if attitude_value == "sun_pointing" else self.optics.nadir_projected_area_factor
        absorb_area = float(max(self.optics.area_m2 * solar_absorb_factor, 1e-6))
        emission_area = float(
            max(
                absorb_area + max(0.0, float(self.optics.radiator_area_m2)),
                absorb_area,
            )
        )
        hot_eq_k = self._equilibrium_temperature(
            absorb_area_m2=absorb_area,
            emission_area_m2=emission_area,
            absorptivity=self.optics.absorptivity,
            emissivity=self.optics.emissivity,
            eclipse_fraction=0.0,
            albedo_fraction=self.optics.albedo_fraction,
            ir_flux_W_m2=self.optics.ir_flux_W_m2,
        )
        cold_eq_k = self._equilibrium_temperature(
            absorb_area_m2=absorb_area,
            emission_area_m2=emission_area,
            absorptivity=self.optics.absorptivity,
            emissivity=self.optics.emissivity,
            eclipse_fraction=1.0,
            albedo_fraction=0.0,
            ir_flux_W_m2=self.optics.ir_flux_W_m2,
        )
        period_s = float(orbital_period_result(float(orbit_altitude_km)).period_s)
        mean_k = float((1.0 - eclipse) * hot_eq_k + eclipse * cold_eq_k)
        # First-pass cyclic amplitude scales with actual sun/eclipse duty.
        # This collapses the swing to ~0 when eclipse_fraction -> 0 or 1.
        eclipse_transition_factor = float(max(0.0, min(1.0, 4.0 * eclipse * (1.0 - eclipse))))
        amplitude_k = float(max(0.0, (hot_eq_k - cold_eq_k) * 0.5 * eclipse_transition_factor))
        return (
            HostProfile(mean_K=mean_k, amplitude_K=amplitude_k, period_s=period_s),
            beta_deg,
            attitude_value,
            eclipse,
            hot_eq_k,
            cold_eq_k,
        )

    def _host_regulated_boundary(
        self,
        *,
        case: "StandardCase",
        orbit_altitude_km: float,
        inclination_deg: float,
        attitude: str | None,
    ) -> ResolvedHostBoundary:
        context_profile, beta_deg, attitude_value, eclipse, hot_eq_k, cold_eq_k = (
            self._derive_free_surface_profile(
                case=case,
                orbit_altitude_km=orbit_altitude_km,
                inclination_deg=inclination_deg,
                attitude=attitude,
            )
        )
        declared_min = self.host_interface_min_K
        declared_max = self.host_interface_max_K
        if declared_min is not None and declared_max is not None:
            low_k = float(min(declared_min, declared_max))
            high_k = float(max(declared_min, declared_max))
            regulated_profile = HostProfile(
                mean_K=float(0.5 * (low_k + high_k)),
                amplitude_K=float(max(0.0, 0.5 * (high_k - low_k))),
                period_s=context_profile.period_s,
            )
            return ResolvedHostBoundary(
                host_profile=regulated_profile,
                host_profile_source="host_regulated_interface",
                provider_kind=BOUNDARY_PROVIDER_HOST_REGULATED,
                boundary_source="host_interface_declared",
                host_authority_state="sourced",
                beta_deg=float(beta_deg),
                attitude=attitude_value,
                eclipse_fraction=eclipse,
                host_eq_sunlit_K=hot_eq_k,
                host_eq_eclipse_K=cold_eq_k,
            )
        return ResolvedHostBoundary(
            host_profile=case.host_profile,
            host_profile_source="asserted_profile",
            provider_kind=BOUNDARY_PROVIDER_HOST_REGULATED,
            boundary_source="host_interface_asserted_fallback",
            host_authority_state="open",
            beta_deg=float(beta_deg),
            attitude=attitude_value,
            eclipse_fraction=eclipse,
            host_eq_sunlit_K=hot_eq_k,
            host_eq_eclipse_K=cold_eq_k,
        )

    def _free_surface_flux_boundary(
        self,
        *,
        case: "StandardCase",
        orbit_altitude_km: float,
        inclination_deg: float,
        attitude: str | None,
    ) -> ResolvedHostBoundary:
        profile, beta_deg, attitude_value, eclipse, hot_eq_k, cold_eq_k = self._derive_free_surface_profile(
            case=case,
            orbit_altitude_km=orbit_altitude_km,
            inclination_deg=inclination_deg,
            attitude=attitude,
        )
        return ResolvedHostBoundary(
            host_profile=profile,
            host_profile_source="analytic_orbital_flux",
            provider_kind=BOUNDARY_PROVIDER_FREE_SURFACE_FLUX,
            boundary_source="free_surface_flux_radiator",
            host_authority_state="modeled",
            beta_deg=float(beta_deg),
            attitude=attitude_value,
            eclipse_fraction=eclipse,
            host_eq_sunlit_K=hot_eq_k,
            host_eq_eclipse_K=cold_eq_k,
        )


@dataclass(frozen=True)
class StandardCase:
    """One of the nine standard cases from Thermal_model.md §First cases.

    `operating_mode` is one of THERMAL_OPERATING_MODES. For cyclic
    cases X1/X2/X3 the mode is the dominant slice of the orbit per
    the Phase A single-mode simplification."""

    case_id: str
    name: str
    host_profile: HostProfile
    operating_mode: str
    heater_enabled: bool
    duration_s: float
    initial_T_K: float  # noqa: N815  # uniform initial T applied to all dynamic nodes
    attitude: str | None = None
    beta_deg: float | None = None
    eclipse_fraction: float | None = None
    host_eq_sunlit_K: float | None = None  # noqa: N815
    host_eq_eclipse_K: float | None = None  # noqa: N815
    host_profile_source: str = "asserted_profile"
    phase: str = "on_orbit"
    provider_kind: str | None = None
    boundary_source: str | None = None
    host_authority_state: str | None = None
    fidelity_method: str = THERMAL_FIDELITY_ASSERTED_PROFILE
    fidelity_rung: str = "rung 0"


# Per Thermal_model.md §First cases. Numerical conversions:
#   +40°C = 313.15 K, +45°C = 318.15 K
#   0°C = 273.15 K, -10°C = 263.15 K
#   +30°C / +10°C → mean 293.15 K, amplitude ±10 K (X1)
#   +20°C / 0°C   → mean 283.15 K, amplitude ±10 K (X2)
#   +40°C / +25°C → mean 305.65 K, amplitude ±7.5 K (X3)
#   +25°C = 298.15 K (D1)
#
# Steady-state duration: 30000 s = ~6.5× the conservative slow eigenmode
# of the 30-node network (estimated at ~4500 s; verified empirically
# in step 4b).
#
# Cyclic duration: 54000 s = exactly 10 orbits of 90-min period.
# Per Thermal_model.md §Case X1: "Simulate 10 orbits minimum."
#
# Dwell durations: D1 = 28800 s (8 h), D2 = 14400 s (4 h) — midpoints
# of the §First cases recommended ranges.
_STANDARD_CASES: tuple[StandardCase, ...] = (
    StandardCase(
        case_id="H1",
        name="Steady hot operational",
        host_profile=HostProfile(mean_K=313.15),
        operating_mode="SCI_H",
        heater_enabled=True,
        duration_s=30000.0,
        initial_T_K=_BIOLOGY_SETPOINT_K,
    ),
    StandardCase(
        case_id="H2",
        name="Steady hot safe mode",
        host_profile=HostProfile(mean_K=318.15),
        operating_mode="SAFE",
        heater_enabled=False,  # per §Case H2 — disabled unless survival requires
        duration_s=30000.0,
        initial_T_K=_BIOLOGY_SETPOINT_K,
    ),
    StandardCase(
        case_id="C1",
        name="Steady cold operational",
        host_profile=HostProfile(mean_K=273.15),
        operating_mode="SCI_L",
        heater_enabled=True,
        duration_s=30000.0,
        initial_T_K=_BIOLOGY_SETPOINT_K,
    ),
    StandardCase(
        case_id="C2",
        name="Steady cold survival (unpowered branch)",
        host_profile=HostProfile(mean_K=263.15),
        operating_mode="SAFE",
        heater_enabled=False,  # unpowered survival per §Case C2
        duration_s=30000.0,
        initial_T_K=_BIOLOGY_SETPOINT_K,
    ),
    StandardCase(
        case_id="X1",
        name="Nominal cyclic orbit",
        host_profile=HostProfile(mean_K=293.15, amplitude_K=10.0, period_s=5400.0),
        operating_mode="SCI_L",  # dominant slice (20+60 of 90 min)
        heater_enabled=True,
        duration_s=54000.0,
        initial_T_K=_BIOLOGY_SETPOINT_K,
    ),
    StandardCase(
        case_id="X2",
        name="Cold-biased cyclic orbit",
        host_profile=HostProfile(mean_K=283.15, amplitude_K=10.0, period_s=5400.0),
        operating_mode="HK",  # dominant slice per §Case X2
        heater_enabled=True,
        duration_s=54000.0,
        initial_T_K=_BIOLOGY_SETPOINT_K,
    ),
    StandardCase(
        case_id="X3",
        name="Hot-biased cyclic orbit",
        host_profile=HostProfile(mean_K=305.65, amplitude_K=7.5, period_s=5400.0),
        operating_mode="SCI_L",  # dominant slice (SCI_H only first 20 min)
        heater_enabled=True,
        duration_s=54000.0,
        initial_T_K=_BIOLOGY_SETPOINT_K,
    ),
    StandardCase(
        case_id="D1",
        name="Powered launch-delay dwell",
        host_profile=HostProfile(mean_K=298.15),
        operating_mode="HK",
        heater_enabled=True,
        duration_s=28800.0,  # 8 hours
        initial_T_K=_BIOLOGY_SETPOINT_K,
    ),
    StandardCase(
        case_id="D2",
        name="Unpowered delay/recovery dwell (cold variant)",
        host_profile=HostProfile(mean_K=263.15),
        operating_mode="SAFE",
        heater_enabled=False,
        duration_s=14400.0,  # 4 hours
        initial_T_K=_BIOLOGY_SETPOINT_K,
    ),
)


def default_biology_setpoint_K() -> float:  # noqa: N802  # K = Kelvin
    """Return the canonical biology heater-control setpoint used by Tier-3."""

    return float(_BIOLOGY_SETPOINT_K)


def standard_case_catalogue() -> dict[str, StandardCase]:
    """Return canonical Tier-3 standard cases keyed by `case_id`."""

    return {case.case_id: case for case in _STANDARD_CASES}


def standard_case_heater_enabled_map() -> dict[str, bool]:
    """Return canonical powered/unpowered flags keyed by `case_id`."""

    return {case.case_id: bool(case.heater_enabled) for case in _STANDARD_CASES}


def first_limit_crossing_time_s(
    t_s: np.ndarray,
    t_sample_mean_K_history: np.ndarray,  # noqa: N803  # K = Kelvin
    min_limit_K: float,  # noqa: N803  # K = Kelvin
    max_limit_K: float,  # noqa: N803  # K = Kelvin
) -> float | None:
    """Return first time the sample-mean trajectory exits `[min_limit, max_limit]`.

    Crossing time is linearly interpolated between the bracketing samples.
    Returns ``None`` when no crossing occurs within the simulated window.
    """

    if len(t_s) == 0 or len(t_sample_mean_K_history) == 0:
        return None
    n_points = min(len(t_s), len(t_sample_mean_K_history))
    if n_points == 0:
        return None

    lower = float(min(min_limit_K, max_limit_K))
    upper = float(max(min_limit_K, max_limit_K))
    times = np.asarray(t_s[:n_points], dtype=np.float64)
    values = np.asarray(t_sample_mean_K_history[:n_points], dtype=np.float64)

    if values[0] < lower or values[0] > upper:
        return float(times[0])

    for idx in range(1, n_points):
        prev_t = float(times[idx - 1])
        curr_t = float(times[idx])
        prev_v = float(values[idx - 1])
        curr_v = float(values[idx])
        if lower <= curr_v <= upper:
            continue

        boundary = lower if curr_v < lower else upper
        delta_v = curr_v - prev_v
        if abs(delta_v) < 1e-12:
            return curr_t
        fraction = (boundary - prev_v) / delta_v
        fraction = float(np.clip(fraction, 0.0, 1.0))
        return prev_t + fraction * (curr_t - prev_t)

    return None


@dataclass(frozen=True, eq=False)
class LumpedThermalResult:
    """Per-case result of compute_orbital_thermal. `eq=False` because
    numpy array equality is ambiguous; tests compare scalar fields.

    Fields:
      case_id, case_name         — from the StandardCase
      t_s                        — time grid (n_eval_points,)
      T_K                        — temperature trajectory (n_dynamic, n_eval_points)
      dynamic_node_ids           — ordered tuple of node IDs in T_K row order
      t_sample_mean_K_history    — (T_1 + T_2)/2 at each t (n_eval_points,)
      t_sample_mean_final_K      — last value of t_sample_mean_K_history
      t_sample_max_K             — max of T_K[sample_nodes, :] over both nodes and time
      t_sample_min_K             — min likewise
      heater_duty_fraction       — trapezoid(heater_frac, t) / (t_end - t_start)
      method_used                — "RK45" or "Radau"
      rk45_completed             — from the underlying _IntegrationResult
      wall_clock_s               — perf_counter delta around solve_ivp
      assumption_class           — locked at "phase_a_control_approximation"
                                   (sigmoid heater + linearised radiation +
                                   first_pass_scoping catalogue values)
      dense_sol                  — scipy OdeSolution interpolant (when caller
                                   passed dense_output=True); None otherwise.
                                   Lets diagnostic callers evaluate the
                                   trajectory on an analysis grid finer than
                                   the production output grid — see the
                                   step-5 cyclic-attenuation test."""

    case_id: str
    case_name: str
    t_s: np.ndarray
    T_K: np.ndarray  # noqa: N815  # K = Kelvin
    dynamic_node_ids: tuple[int, ...]
    t_sample_mean_K_history: np.ndarray  # noqa: N815  # K = Kelvin
    t_sample_mean_final_K: float  # noqa: N815  # K = Kelvin
    t_sample_max_K: float  # noqa: N815  # K = Kelvin
    t_sample_min_K: float  # noqa: N815  # K = Kelvin
    heater_duty_fraction: float
    method_used: str
    rk45_completed: bool
    wall_clock_s: float
    assumption_class: str
    dense_sol: Any | None
    fidelity_method: str = THERMAL_FIDELITY_ASSERTED_PROFILE
    fidelity_rung: str = "rung 0"
    host_profile_source: str = "asserted_profile"
    beta_deg: float | None = None
    attitude: str | None = None
    eclipse_fraction: float | None = None
    host_mean_K: float | None = None  # noqa: N815
    host_amplitude_K: float | None = None  # noqa: N815
    host_period_s: float | None = None
    host_eq_sunlit_K: float | None = None  # noqa: N815
    host_eq_eclipse_K: float | None = None  # noqa: N815
    provider_kind: str | None = None
    boundary_source: str | None = None
    host_authority_state: str | None = None


def _build_rhs_closure(
    case: StandardCase,
    nodes: NodeSet,
    couplings: CouplingSet,
    heater_max_W_per_element: tuple[float, float],  # noqa: N803
    heater_setpoint_K: float,  # noqa: N803  # K = Kelvin
    heater_sigmoid_bandwidth_K: float,  # noqa: N803  # K = Kelvin
    conductance_variant: str,
) -> tuple[Callable[[float, np.ndarray], np.ndarray], np.ndarray, np.ndarray, dict[str, Any]]:
    """Compose the RHS closure + helpers for a single case.

    Returns ``(rhs, T_init, C_array, diag)`` where ``diag`` carries the
    sample/heater node indices needed for post-process diagnostics."""

    dynamic_nodes = nodes.dynamic_nodes
    n_dyn = len(dynamic_nodes)
    boundary_node = nodes.boundary_nodes[0]

    # Capacitance per dynamic node. The dynamic_nodes property filters
    # out boundary sentinels (cp = None), so the multiplication is safe
    # — the assertion narrows the type for the static checker.
    cp_values: list[float] = []
    for n in dynamic_nodes:
        assert n.cp_J_per_kgK is not None, (
            f"NodeSet.dynamic_nodes returned boundary node {n.id} with cp=None"
        )
        cp_values.append(n.mass_kg * n.cp_J_per_kgK)
    C_array = np.array(cp_values, dtype=np.float64)  # noqa: N806  # C = capacitance

    # Node ID → index map. Boundary at index n_dyn (last position).
    id_to_dyn_idx = {n.id: i for i, n in enumerate(dynamic_nodes)}
    boundary_idx = n_dyn
    boundary_id = boundary_node.id

    def _idx(node_id: int) -> int:
        if node_id == boundary_id:
            return boundary_idx
        return id_to_dyn_idx[node_id]

    n_total = n_dyn + 1
    G_matrix = np.zeros((n_total, n_total), dtype=np.float64)  # noqa: N806
    for entry in couplings.entries:
        i = _idx(entry.from_node)
        j = _idx(entry.to_node)
        g = entry.g_for_variant(conductance_variant)
        G_matrix[i, j] += g
        G_matrix[j, i] += g  # symmetric

    # Internal power per dynamic node (constant per case for Phase A).
    internal_power_array = np.array(
        [n.power_W_in_mode(case.operating_mode) for n in dynamic_nodes],
        dtype=np.float64,
    )

    heater_idx_1 = id_to_dyn_idx[8]
    heater_idx_2 = id_to_dyn_idx[9]
    heater_max_1, heater_max_2 = heater_max_W_per_element

    sample_idx_1 = id_to_dyn_idx[1]
    sample_idx_2 = id_to_dyn_idx[2]

    heater_enabled = case.heater_enabled
    host_profile = case.host_profile

    def rhs(t: float, T_dyn: np.ndarray) -> np.ndarray:  # noqa: N803
        T_full = np.empty(n_total)  # noqa: N806
        T_full[:n_dyn] = T_dyn
        T_full[boundary_idx] = host_profile.T_K(t)

        # Coupling flux: Q_i = Σ_j G_ij (T_j - T_i)
        delta_T = T_full[None, :] - T_full[:, None]  # noqa: N806
        Q_into_node = (G_matrix * delta_T).sum(axis=1)  # noqa: N806
        Q_dyn = Q_into_node[:n_dyn]  # noqa: N806

        Q_dyn = Q_dyn + internal_power_array  # noqa: N806

        if heater_enabled:
            T_sample_mean = 0.5 * (T_dyn[sample_idx_1] + T_dyn[sample_idx_2])  # noqa: N806
            # Option X — sigmoid bang-bang. heater_frac → 1 when T_sample
            # is below setpoint (heater on), → 0 when above (heater off).
            # Argument clamped to ±50 to prevent math.exp overflow when
            # the sample excurses far from setpoint (e.g., low-variant
            # conductance sweeps where H1 sample can exceed 360 K =
            # 1000+ K from setpoint when divided by bandwidth 0.05).
            # At ±50 the sigmoid has already saturated to 0 or 1 to
            # within ~1e-22 — clipping does not affect heater behaviour.
            sigmoid_arg = (T_sample_mean - heater_setpoint_K) / heater_sigmoid_bandwidth_K
            sigmoid_arg = max(-50.0, min(50.0, sigmoid_arg))
            heater_frac = 1.0 / (1.0 + math.exp(sigmoid_arg))
            Q_dyn = Q_dyn.copy()  # Q_into_node was a view; ensure write-safe
            Q_dyn[heater_idx_1] = Q_dyn[heater_idx_1] + heater_frac * heater_max_1
            Q_dyn[heater_idx_2] = Q_dyn[heater_idx_2] + heater_frac * heater_max_2

        return Q_dyn / C_array

    T_init = np.full(n_dyn, case.initial_T_K)  # noqa: N806
    diag = {
        "n_dynamic": n_dyn,
        "sample_idx_1": sample_idx_1,
        "sample_idx_2": sample_idx_2,
        "heater_setpoint_K": heater_setpoint_K,
        "heater_sigmoid_bandwidth_K": heater_sigmoid_bandwidth_K,
        "dynamic_node_ids": tuple(n.id for n in dynamic_nodes),
    }
    return rhs, T_init, C_array, diag


def compute_orbital_thermal(
    case: StandardCase,
    node_params: NodeSet,
    coupling_params: CouplingSet,
    *,
    heater_max_W_per_element: tuple[float, float] = (1.5, 0.8),  # noqa: N803
    heater_setpoint_K: float = _BIOLOGY_SETPOINT_K,  # noqa: N803
    heater_sigmoid_bandwidth_K: float = 0.05,  # noqa: N803
    conductance_variant: str = "nominal",
    force_radau: bool = False,
    n_eval_points: int = 500,
    dense_output: bool = False,
) -> LumpedThermalResult:
    """Tier-3 single-case driver. Integrates the 30-node lumped
    conduction/radiation ODE over the case's duration and returns a
    LumpedThermalResult with the biology-relevant diagnostics.

    Parameters
    ----------
    case:
        The StandardCase to run (one of `_STANDARD_CASES`, or a custom
        instance for non-canonical analyses).
    node_params:
        Loaded from `data/catalogue/thermal/node_params_m1.yaml`.
    coupling_params:
        Loaded from `data/catalogue/thermal/coupling_params_m1.yaml`.
    heater_max_W_per_element:
        Rated heater output for nodes 8 and 9 in W. Defaults to the
        CSV nominal values (1.5 W, 0.8 W).
    heater_setpoint_K:
        Bang-bang control setpoint. Defaults to 310.15 K (37 °C biology
        compliance setpoint).
    heater_sigmoid_bandwidth_K:
        Sigmoid bandwidth for the Option X bang-bang approximation.
        Defaults to 0.05 K (max transition error 0.025 K, well inside
        the 0.1 K regression tolerance).
    conductance_variant:
        One of "nominal", "low", "high". Only affects conduction
        couplings — radiation entries return nominal regardless
        (locked at step 2 + step 3).
    force_radau:
        Skip RK45 and use Radau directly. compute_thermal_margin (step
        4b) passes True after the Jacobian pre-check confirms the
        network is stiff. Callers using compute_orbital_thermal
        standalone must decide for themselves.
    n_eval_points:
        Number of output time points (uniform grid 0 .. duration_s).

    Returns
    -------
    LumpedThermalResult
        Carries the trajectory, biology-quantity diagnostics, heater
        duty fraction, and integration-method metadata.
    """
    rhs, T_init, _C_array, diag = _build_rhs_closure(
        case=case,
        nodes=node_params,
        couplings=coupling_params,
        heater_max_W_per_element=heater_max_W_per_element,
        heater_setpoint_K=heater_setpoint_K,
        heater_sigmoid_bandwidth_K=heater_sigmoid_bandwidth_K,
        conductance_variant=conductance_variant,
    )

    t_eval = np.linspace(0.0, case.duration_s, n_eval_points)

    start = time.perf_counter()
    integration = _integrate_lumped_ode(
        rhs,
        T_init,
        t_span_s=(0.0, case.duration_s),
        t_eval_s=t_eval,
        force_radau=force_radau,
        dense_output=dense_output,
    )
    wall_clock_s = time.perf_counter() - start

    # Biology compliance diagnostics
    sample_mean_history = 0.5 * (
        integration.T_K[diag["sample_idx_1"]]
        + integration.T_K[diag["sample_idx_2"]]
    )
    sample_combined = integration.T_K[
        [diag["sample_idx_1"], diag["sample_idx_2"]], :
    ]

    if case.heater_enabled:
        # Clamp sigmoid argument to ±50 to match the rhs closure (avoids
        # RuntimeWarning from np.exp on excursions far from setpoint).
        sigmoid_args = np.clip(
            (sample_mean_history - diag["heater_setpoint_K"])
            / diag["heater_sigmoid_bandwidth_K"],
            -50.0,
            50.0,
        )
        heater_frac_history = 1.0 / (1.0 + np.exp(sigmoid_args))
        # numpy 1.x: trapz. numpy 2.x renamed it to trapezoid. This
        # codebase pins numpy 1.26 so np.trapz is canonical here.
        duty = float(
            np.trapz(heater_frac_history, integration.t_s)
            / (integration.t_s[-1] - integration.t_s[0])
        )
    else:
        duty = 0.0

    return LumpedThermalResult(
        case_id=case.case_id,
        case_name=case.name,
        t_s=integration.t_s,
        T_K=integration.T_K,
        dynamic_node_ids=diag["dynamic_node_ids"],
        t_sample_mean_K_history=sample_mean_history,
        t_sample_mean_final_K=float(sample_mean_history[-1]),
        t_sample_max_K=float(np.max(sample_combined)),
        t_sample_min_K=float(np.min(sample_combined)),
        heater_duty_fraction=duty,
        method_used=integration.method_used,
        rk45_completed=integration.rk45_completed,
        wall_clock_s=wall_clock_s,
        assumption_class="phase_a_control_approximation",
        dense_sol=integration.dense_sol,
        fidelity_method=case.fidelity_method,
        fidelity_rung=case.fidelity_rung,
        host_profile_source=case.host_profile_source,
        beta_deg=case.beta_deg,
        attitude=case.attitude,
        eclipse_fraction=case.eclipse_fraction,
        host_mean_K=case.host_profile.mean_K,
        host_amplitude_K=case.host_profile.amplitude_K,
        host_period_s=case.host_profile.period_s,
        host_eq_sunlit_K=case.host_eq_sunlit_K,
        host_eq_eclipse_K=case.host_eq_eclipse_K,
        provider_kind=case.provider_kind,
        boundary_source=case.boundary_source,
        host_authority_state=case.host_authority_state,
    )


# Note: compute_orbital_thermal is intentionally NOT added to
# AVAILABLE_METHODS. That registry is the Tier-1 surface (single-node
# Stefan-Boltzmann equilibrium + heater_power + thermal_control_mass)
# consumed by the legacy MDA via the shim at
# analyses/structures/thermal_orbital.py. Mixing Tier-3 callables into
# it would break the legacy test_registry_keys contract and conflate
# the two tiers. compute_orbital_thermal is reachable via direct import
# from `analyses.thermal_orbital`.


# ──────────────────────────────────────────────────────────────────────
# P44B Bundle A step 4b — multi-case aggregator + Jacobian pre-check
# ──────────────────────────────────────────────────────────────────────
#
# Design decisions locked at step 4b authorisation:
#
#   - Two-sided margin (β). The summary scalar `thermal_margin_K` is
#     min(hot, cold) — a hot-only definition would silently pass a
#     cold-failed case (regulatorily indefensible). Component fields
#     `thermal_margin_hot_K` and `thermal_margin_cold_K` are stored
#     alongside the scalar so a reviewer can tell which constraint
#     dominates (the engineering response differs: thermal isolation
#     vs heater power).
#
#   - Biology limits at 37 °C ± 1 K per programme requirement.
#     `biology_hot_limit_K=311.15`, `biology_cold_limit_K=309.15`.
#     The bang-bang heater control band sits ±0.5 K inside each limit
#     (heater holds T_sample within [309.65, 310.65] K when effective).
#
#   - `biology_limits_source` is REQUIRED (positional) on
#     compute_thermal_margin. Callers must declare the source of the
#     limits at the call site — no default sentinel. The string is
#     stored on the result so the frozen fixture is self-contained.
#
#   - Jacobian pre-check at t=0, T_nominal. O(n²) build + O(n³) eigvals
#     is microseconds for n=29 — negligible vs the 9-case integration
#     cost. If stiffness ratio > 100 (standard engineering threshold),
#     all 9 cases call _integrate_lumped_ode(..., force_radau=True) —
#     no RK45 burn at all. For the M1 30-node network the stiffness
#     ratio is ~2000× nominally; force_radau is the operative path.
#
#   - D3 PENDING band semantics. `uncertainty_pct=None` OR any-sigma-null
#     produces `band_low=None`, `band_high=None`, `band_status="PENDING"`
#     (never a zero-width band). A UserWarning is emitted at the
#     compute_thermal_margin call site.
#
#   - `worst_case_id` is the case where min(margin_hot, margin_cold)
#     is most negative (or, when all cases pass, where the summary
#     scalar is smallest positive). For conductance variant sweeps:
#     a hot-case-limited architecture has its worst variant at
#     conductance_variant="low" (less heat rejection → higher sample).
#     This is asserted in step 5's test_conductance_variant_low_is_harder.


def _build_jacobian(
    nodes: NodeSet,
    couplings: CouplingSet,
    *,
    conductance_variant: str = "nominal",
) -> np.ndarray:
    """Build the dynamic-only Jacobian J of the linearised lumped ODE
    at the operating point.

    For the network ``dT_i/dt = (1/C_i) · [Q_internal_i + Σ_j G_ij (T_j - T_i)]``:

      J[i,j] = G_ij / C_i              for i ≠ j (both dynamic)
      J[i,i] = -(Σ_k G_ik) / C_i       summed over ALL neighbours k
                                       (dynamic AND boundary)

    Boundary couplings (to node 30) absorb into the diagonal of the
    connected dynamic node — there is no boundary-node row or column
    in the Jacobian because the boundary temperature is imposed, not
    solved. Heater contributions (Option X sigmoid) are not included
    in the Jacobian: at the operating point the sigmoid sensitivity
    `d(heater_frac)/dT_sample` is order `1/bandwidth_K = 20 K⁻¹`, but
    it scales `heater_max ≈ 2 W` against `C_chamber ≈ 18 J/K`, giving
    an additional Jacobian entry of magnitude ~2 s⁻¹ on the sample
    diagonal. This is comparable to the fastest existing eigenmode
    (τ_fast ≈ 0.5 s) — adding it would not change the stiffness ratio
    order of magnitude, only its precise value. Excluded for Phase A
    simplicity; the stiffness threshold (>100) has 20× headroom over
    any heater-contribution effect.
    """
    dynamic_nodes = nodes.dynamic_nodes
    n_dyn = len(dynamic_nodes)
    boundary_id = nodes.boundary_nodes[0].id

    # Capacitance per dynamic node (same calc as _build_rhs_closure).
    capacitances: list[float] = []
    for n in dynamic_nodes:
        assert n.cp_J_per_kgK is not None
        capacitances.append(n.mass_kg * n.cp_J_per_kgK)
    C_array = np.array(capacitances, dtype=np.float64)  # noqa: N806

    id_to_dyn_idx = {n.id: i for i, n in enumerate(dynamic_nodes)}

    J = np.zeros((n_dyn, n_dyn), dtype=np.float64)  # noqa: N806

    for entry in couplings.entries:
        g = entry.g_for_variant(conductance_variant)
        i_id, j_id = entry.from_node, entry.to_node
        i_dyn = id_to_dyn_idx.get(i_id) if i_id != boundary_id else None
        j_dyn = id_to_dyn_idx.get(j_id) if j_id != boundary_id else None

        # Off-diagonal entries — both ends dynamic.
        if i_dyn is not None and j_dyn is not None:
            J[i_dyn, j_dyn] += g / C_array[i_dyn]
            J[j_dyn, i_dyn] += g / C_array[j_dyn]

        # Diagonal contribution — affects the dynamic-side endpoint(s).
        if i_dyn is not None:
            J[i_dyn, i_dyn] -= g / C_array[i_dyn]
        if j_dyn is not None:
            J[j_dyn, j_dyn] -= g / C_array[j_dyn]

    return J


def _compute_stiffness_ratio(jacobian: np.ndarray) -> float:
    """Return |λ_max| / |λ_min| over the negative-real eigenvalues of
    the Jacobian. Returns 1.0 if fewer than 2 valid eigenvalues
    (well-conditioned system; no stiffness)."""
    eigvals = np.linalg.eigvals(jacobian)
    neg_real = np.abs(eigvals.real[eigvals.real < -1e-12])
    if len(neg_real) < 2:
        return 1.0
    return float(neg_real.max() / neg_real.min())


def _compute_uq_band(
    nominal_margin_K: float,  # noqa: N803  # K = Kelvin
    uncertainty_pct: dict[str, float | None] | None,
    conductance_variant: str,
) -> tuple[float | None, float | None, str]:
    """Compute the Tier-1 analytical UQ band on `thermal_margin_K`.

    D3 PENDING invariant (locked at activation 2026-06-14):
      `uncertainty_pct is None` OR any-sigma-null →
        (None, None, "PENDING")
      Never a zero-width band. Explicit declared absence beats implicit
      zero (mirrors P41 SENTINEL semantic). Emits UserWarning at the
      caller's call site.

    When sigmas populate, the band is a Tier-1 analytical envelope
    computed as `margin ± sigma_combined × characteristic_scale_K`,
    where `sigma_combined` is the quadrature sum of the three
    fractional sigmas (host_provision_pct, dissipation_pct,
    conduction_coefficient_pct) and `characteristic_scale_K = 30 K`
    matches the host day/night swing magnitude. This is a Phase A
    placeholder for the proper finite-difference sensitivity analysis
    that a future phase / audit will replace it with.
    """
    if uncertainty_pct is None or any(v is None for v in uncertainty_pct.values()):
        warnings.warn(
            "ThermalMarginResult UQ band is PENDING — one or more "
            "thermal _pct sigmas in uncertainty_models.yaml is null. "
            "Band will populate when P32 host_provision_pct / "
            "dissipation_pct / conduction_coefficient_pct are sourced.",
            UserWarning,
            stacklevel=3,  # surface at the compute_thermal_margin caller
        )
        return None, None, "PENDING"

    # The any(v is None ...) early return above guarantees all values
    # are non-None here; the explicit assertion narrows the type for
    # the static checker.
    sigma_values: list[float] = []
    for v in uncertainty_pct.values():
        assert v is not None
        sigma_values.append(v)
    sigma_combined = math.sqrt(sum(s ** 2 for s in sigma_values))
    characteristic_scale_K = 30.0  # noqa: N806
    half_width = sigma_combined * characteristic_scale_K
    band_status = "NOMINAL" if conductance_variant == "nominal" else "VARIANT"
    return (
        nominal_margin_K - half_width,
        nominal_margin_K + half_width,
        band_status,
    )


@dataclass(frozen=True, eq=False)
class ThermalMarginResult:
    """9-case aggregation of compute_orbital_thermal — the canonical
    Tier-3 result consumed by Phase 47 `compute_icd_compliance` for the
    thermal_margin ICD field.

    Two-sided margin definition (β, locked at step 4b):

      thermal_margin_hot_K  = min over all cases of (biology_hot_limit_K - sample_max_K)
      thermal_margin_cold_K = min over all cases of (sample_min_K - biology_cold_limit_K)
      thermal_margin_K      = min(thermal_margin_hot_K, thermal_margin_cold_K)
      worst_case_id         = case that produced the worse of hot/cold

    Positive = within limit. Components aggregate INDEPENDENTLY across
    the 9 cases — the hot-side worst (often from H1/H2/X3 ops-mode
    overheating) and the cold-side worst (often from C2/D2 unpowered
    cooldown) can come from DIFFERENT cases. This is intentional:
    a reviewer seeing only the worst-case scalar would miss the other
    side's finding. The component fields force both findings to be
    reported.

    The summary scalar feeds the biology_compliance_pass flag
    (= scalar >= 0.0) and the ICD compliance matrix cell."""

    case_results: tuple[LumpedThermalResult, ...]
    # Two-sided margin components — diagnostic fields
    thermal_margin_hot_K: float  # noqa: N815  # K = Kelvin
    thermal_margin_cold_K: float  # noqa: N815  # K = Kelvin
    # Summary scalar — the tighter of the two
    thermal_margin_K: float  # noqa: N815  # K = Kelvin
    worst_case_id: str
    # Limits — stored on result so the frozen fixture is self-contained
    biology_hot_limit_K: float  # noqa: N815  # K = Kelvin
    biology_cold_limit_K: float  # noqa: N815  # K = Kelvin
    biology_limits_source: str
    # UQ band on the summary scalar (D3 PENDING semantics)
    band_low: float | None
    band_high: float | None
    band_status: str  # "PENDING" | "NOMINAL" | "VARIANT"
    # Compliance flag
    biology_compliance_pass: bool
    # Integrator diagnostics
    stiffness_ratio: float
    force_radau_used: bool
    total_wall_clock_s: float  # noqa: N815  # s = seconds
    assumption_class: str  # = "phase_a_control_approximation"


def compute_thermal_margin(
    node_params: NodeSet,
    coupling_params: CouplingSet,
    biology_hot_limit_K: float,  # noqa: N803  # K = Kelvin
    biology_cold_limit_K: float,  # noqa: N803  # K = Kelvin
    biology_limits_source: str,
    *,
    conductance_variant: str = "nominal",
    uncertainty_pct: dict[str, float | None] | None = None,
    heater_max_W_per_element: tuple[float, float] = (1.5, 0.8),  # noqa: N803
    heater_setpoint_K: float = _BIOLOGY_SETPOINT_K,  # noqa: N803
    heater_sigmoid_bandwidth_K: float = 0.05,  # noqa: N803
    n_eval_points: int = 500,
    stiffness_threshold: float = 100.0,
    cases: tuple[StandardCase, ...] | None = None,
    thermal_fidelity_method: str = THERMAL_FIDELITY_ASSERTED_PROFILE,
    orbit_altitude_km: float | None = None,
    inclination_deg: float | None = None,
    beta_override_deg: float | None = None,
    boundary_optics: HostBoundaryOptics | None = None,
    host_boundary_provider: HostBoundaryProvider | None = None,
) -> ThermalMarginResult:
    """Tier-3 multi-case aggregator. Runs all 9 standard cases and
    returns a `ThermalMarginResult` with the worst-case margin against
    the programme biology limits.

    Stiffness pre-check:
      A Jacobian eigenvalue analysis at the operating point determines
      whether RK45 should be skipped for all 9 cases. The 30-node M1
      network's stiffness ratio is ~2000× (well above the 100×
      threshold), so `force_radau_used` will be True for the M1
      catalogue — every case goes directly to Radau.

    Parameters
    ----------
    node_params, coupling_params:
        Loaded from `data/catalogue/thermal/*.yaml`.
    biology_hot_limit_K, biology_cold_limit_K:
        Biology compliance bounds. The programme requirement is
        37 °C ± 1 K (311.15 K / 309.15 K) — callers MUST declare
        these explicitly; no default-sentinel mode.
    biology_limits_source:
        REQUIRED. String naming the source of the limit values
        (e.g. "programme requirement: 37 °C ± 1 K tolerance"). Stored
        on the result so frozen fixtures and downstream consumers can
        carry the provenance without re-passing it.
    conductance_variant:
        "nominal", "low", or "high". Affects conduction couplings
        only — radiation couplings return nominal regardless.
    uncertainty_pct:
        Dict carrying the three P32 thermal `_pct` sigmas
        (`host_provision_pct`, `dissipation_pct`,
        `conduction_coefficient_pct`). Pass `None` (or a dict with
        any-null value) to exercise the D3 PENDING path.
    stiffness_threshold:
        Above this ratio the Jacobian pre-check triggers
        `force_radau=True` for all 9 cases. Default 100.0 is the
        standard engineering stiffness threshold.

    Returns
    -------
    ThermalMarginResult
    """
    # Jacobian pre-check — decides whether RK45 should be skipped.
    jacobian = _build_jacobian(
        node_params, coupling_params, conductance_variant=conductance_variant
    )
    stiffness_ratio = _compute_stiffness_ratio(jacobian)
    force_radau = stiffness_ratio > stiffness_threshold

    selected_fidelity_method = str(
        thermal_fidelity_metadata(thermal_fidelity_method).method_id
    )
    selected_fidelity_rung = str(
        thermal_fidelity_metadata(thermal_fidelity_method).fidelity_rung
    )
    selected_cases = tuple(cases) if cases is not None else _STANDARD_CASES
    if host_boundary_provider is None:
        provider = HostBoundaryProvider(
            selected_fidelity_method,
            optics=boundary_optics,
            beta_override_deg=beta_override_deg,
        )
    else:
        provider = host_boundary_provider
    resolved_cases: tuple[StandardCase, ...]
    if selected_fidelity_method == THERMAL_FIDELITY_ANALYTIC_ORBITAL_FLUX:
        alt_km = float(orbit_altitude_km if orbit_altitude_km is not None else 550.0)
        inc_deg = float(inclination_deg if inclination_deg is not None else 97.5)
        resolved_case_buffer: list[StandardCase] = []
        for case in selected_cases:
            resolved_boundary = provider.boundary_for(
                case,
                orbit_altitude_km=alt_km,
                inclination_deg=inc_deg,
                phase=case.phase,
                provider_kind=case.provider_kind,
            )
            resolved_case_buffer.append(
                replace(
                    case,
                    host_profile=resolved_boundary.host_profile,
                    host_profile_source=resolved_boundary.host_profile_source,
                    provider_kind=resolved_boundary.provider_kind,
                    boundary_source=resolved_boundary.boundary_source,
                    host_authority_state=resolved_boundary.host_authority_state,
                    beta_deg=resolved_boundary.beta_deg,
                    attitude=resolved_boundary.attitude,
                    eclipse_fraction=resolved_boundary.eclipse_fraction,
                    host_eq_sunlit_K=resolved_boundary.host_eq_sunlit_K,
                    host_eq_eclipse_K=resolved_boundary.host_eq_eclipse_K,
                    fidelity_method=selected_fidelity_method,
                    fidelity_rung=selected_fidelity_rung,
                )
            )
        resolved_cases = tuple(resolved_case_buffer)
    else:
        resolved_cases = tuple(
            replace(
                case,
                fidelity_method=selected_fidelity_method,
                fidelity_rung=selected_fidelity_rung,
                host_profile_source="asserted_profile",
                provider_kind=None,
                boundary_source="asserted_profile",
                host_authority_state=None,
            )
            for case in selected_cases
        )

    # Run all cases. force_radau is the same for all cases — the
    # pre-check is a property of the network, not per-case.
    start = time.perf_counter()
    case_results = tuple(
        compute_orbital_thermal(
            case,
            node_params,
            coupling_params,
            heater_max_W_per_element=heater_max_W_per_element,
            heater_setpoint_K=heater_setpoint_K,
            heater_sigmoid_bandwidth_K=heater_sigmoid_bandwidth_K,
            conductance_variant=conductance_variant,
            force_radau=force_radau,
            n_eval_points=n_eval_points,
        )
        for case in resolved_cases
    )
    total_wall_clock_s = time.perf_counter() - start

    # Two-sided margin aggregation — locked at step 4b reporting
    # precision. Component fields aggregate INDEPENDENTLY across cases,
    # so the full two-sided architectural story is visible at a glance:
    #
    #   thermal_margin_hot_K  = min over all cases of (hot_limit - sample_max)
    #   thermal_margin_cold_K = min over all cases of (sample_min - cold_limit)
    #
    # Taking hot/cold from the single worst CASE only would discard the
    # other side's finding — a reviewer seeing only the C2 cold-violation
    # might conclude "just add insulation", missing that H1's hot
    # violation makes more insulation worse operationally. The component
    # fields force both findings to be reported.
    per_case_hot: list[tuple[str, float]] = [
        (r.case_id, biology_hot_limit_K - r.t_sample_max_K) for r in case_results
    ]
    per_case_cold: list[tuple[str, float]] = [
        (r.case_id, r.t_sample_min_K - biology_cold_limit_K) for r in case_results
    ]

    worst_hot_case_id, worst_hot = min(per_case_hot, key=lambda m: m[1])
    worst_cold_case_id, worst_cold = min(per_case_cold, key=lambda m: m[1])

    worst_summary = min(worst_hot, worst_cold)
    worst_case_id = worst_hot_case_id if worst_hot <= worst_cold else worst_cold_case_id

    band_low, band_high, band_status = _compute_uq_band(
        nominal_margin_K=worst_summary,
        uncertainty_pct=uncertainty_pct,
        conductance_variant=conductance_variant,
    )

    return ThermalMarginResult(
        case_results=case_results,
        thermal_margin_hot_K=worst_hot,
        thermal_margin_cold_K=worst_cold,
        thermal_margin_K=worst_summary,
        worst_case_id=worst_case_id,
        biology_hot_limit_K=biology_hot_limit_K,
        biology_cold_limit_K=biology_cold_limit_K,
        biology_limits_source=biology_limits_source,
        band_low=band_low,
        band_high=band_high,
        band_status=band_status,
        biology_compliance_pass=worst_summary >= 0.0,
        stiffness_ratio=stiffness_ratio,
        force_radau_used=force_radau,
        total_wall_clock_s=total_wall_clock_s,
        assumption_class="phase_a_control_approximation",
    )
