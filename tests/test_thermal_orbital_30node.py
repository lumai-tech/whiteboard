"""P44B 30-node lumped thermal model — test suite.

Step-by-step build:

  step 2 (this file's initial form):
    - test_3node_steady_state_no_internal_power
    - test_3node_cyclic_attenuation
    - test_radau_fallback_triggers_on_stiff_path

  step 5 (final form, 11 tests total):
    - test_node_params_schema
    - test_coupling_table_completeness
    - test_steady_hot_case_H1
    - test_steady_cold_case_C1
    - test_cyclic_X1_attenuation
    - test_unpowered_D2_survival
    - test_thermal_margin_aggregation
    - test_uncertainty_band_sign
    - test_frozen_outputs (carries @pytest.mark.slow)
    - test_conductance_variant_low_is_harder
    - test_import_linter

The step-2 tests below exercise the private `_integrate_lumped_ode`
helper directly to de-risk the 30s wall-clock acceptance criterion
before scaling up to 30 nodes. They are not removed when step 5 lands
— they remain as integrator-level regression tests.

Filename intentionally distinct from `tests/test_thermal_orbital.py`,
which carries the 24 legacy tests for the Tier-1 single-node model
(exercised via the deprecation shim at
`analyses/structures/thermal_orbital.py`).
"""
from __future__ import annotations

import numpy as np
import pytest
from scipy.integrate import solve_ivp

from analyses.thermal_orbital import _integrate_lumped_ode


class TestThreeNodeSteadyState:
    """Step 2 test 1 — verify the integrator converges to the expected
    steady-state on a well-conditioned 3-node chain. With Q_internal = 0
    everywhere and a constant host boundary, all dynamic nodes must
    settle at the boundary temperature."""

    def test_3node_steady_state_no_internal_power(self) -> None:
        # Borrowed conceptually from CSV nodes 1-3 (sample / wall / host):
        # all three carry internal_power_W_nominal = 0.0, so the analytical
        # steady-state is T_dynamic = T_host on every dynamic node.
        T_host_K = 310.0  # noqa: N806  # T = temperature; K = Kelvin
        G_sample_wall = 0.5  # noqa: N806  # G = thermal conductance, W/K
        G_wall_host = 0.5  # noqa: N806
        C_sample = 100.0  # noqa: N806  # C = thermal capacitance, J/K
        C_wall = 50.0  # noqa: N806

        def rhs(t: float, T: np.ndarray) -> np.ndarray:  # noqa: ARG001, N803
            T_sample, T_wall = T  # noqa: N806
            q_sample = G_sample_wall * (T_wall - T_sample)
            q_wall = G_sample_wall * (T_sample - T_wall) + G_wall_host * (T_host_K - T_wall)
            return np.array([q_sample / C_sample, q_wall / C_wall])

        T_init = np.array([320.0, 315.0])  # off-equilibrium initial state  # noqa: N806
        # τ_slow derivation (step-2 empirical refinement):
        #   The slow eigenmode is NOT max(C/G) — it's |λ_slow|⁻¹ of the
        #   2×2 Jacobian J. For this fixture:
        #       J = [[-0.005,  0.005], [0.010, -0.020]]
        #       λ_slow ≈ -0.00219, so τ_slow ≈ 457 s.
        #   At t = 10.9 × τ_slow = 5000 s, residual from a 10 K initial
        #   offset is 10 × exp(-10.9) ≈ 1.8e-4 K — comfortably below the
        #   0.01 K test tolerance. (Initial estimate using local C/G
        #   = 200 s gave 0.12 K residual at t=2000 s — the test
        #   actually failed empirically, surfacing the need to compute
        #   the chain's full slow eigenmode rather than the local
        #   capacitance/conductance ratio.)
        result = _integrate_lumped_ode(rhs, T_init, t_span_s=(0.0, 5000.0))

        assert result.method_used == "RK45"
        assert result.rk45_completed is True
        T_sample_final, T_wall_final = result.T_K[:, -1]  # noqa: N806
        assert abs(T_sample_final - T_host_K) < 0.01
        assert abs(T_wall_final - T_host_K) < 0.01


class TestThreeNodeCyclicAttenuation:
    """Step 2 test 2 — verify the integrator captures the expected
    attenuation + phase lag of a thermal mass downstream of a cycling
    host boundary. This is the physics that makes the X1/X2/X3 90-minute
    cyclic cases meaningful at 30 nodes."""

    def test_3node_cyclic_attenuation(self) -> None:
        # Host node cycles ±10 K at 90-minute period (90 min × 60 = 5400 s).
        # Small G_sample_wall + large C_sample → visible attenuation + lag.
        ORBIT_PERIOD_S = 5400.0
        T_host_mean_K = 310.0  # noqa: N806
        T_host_amplitude_K = 10.0  # noqa: N806
        G_sample_wall = 0.05  # noqa: N806  # small conductance → strong attenuation
        G_wall_host = 0.5  # noqa: N806
        C_sample = 500.0  # noqa: N806  # large thermal mass → visible lag
        C_wall = 50.0  # noqa: N806

        def host_T_K(t: float) -> float:  # noqa: N802
            return T_host_mean_K + T_host_amplitude_K * np.sin(2 * np.pi * t / ORBIT_PERIOD_S)

        def rhs(t: float, T: np.ndarray) -> np.ndarray:  # noqa: N803
            T_sample, T_wall = T  # noqa: N806
            q_sample = G_sample_wall * (T_wall - T_sample)
            q_wall = G_sample_wall * (T_sample - T_wall) + G_wall_host * (host_T_K(t) - T_wall)
            return np.array([q_sample / C_sample, q_wall / C_wall])

        T_init = np.array([T_host_mean_K, T_host_mean_K])  # noqa: N806
        # Five orbits — transient decays in the first 1-2, last 2 are
        # quasi-periodic and safe to characterise.
        t_eval = np.linspace(0.0, 5 * ORBIT_PERIOD_S, 1500)
        result = _integrate_lumped_ode(
            rhs, T_init, t_span_s=(0.0, 5 * ORBIT_PERIOD_S), t_eval_s=t_eval
        )

        assert result.method_used == "RK45"

        # Take the last orbit (well past initial transient).
        last_orbit_mask = result.t_s >= 4 * ORBIT_PERIOD_S
        T_sample_last = result.T_K[0, last_orbit_mask]  # noqa: N806
        t_last = result.t_s[last_orbit_mask]
        T_host_last = np.array([host_T_K(t) for t in t_last])  # noqa: N806

        # Attenuation: peak-to-trough on sample < peak-to-trough on host.
        sample_p2p = float(T_sample_last.max() - T_sample_last.min())
        host_p2p = float(T_host_last.max() - T_host_last.min())
        assert sample_p2p < host_p2p, (
            f"Sample peak-to-trough ({sample_p2p:.3f} K) should be attenuated "
            f"below host peak-to-trough ({host_p2p:.3f} K)."
        )

        # Phase lag: sample peak occurs LATER than host peak.
        t_host_peak = float(t_last[int(np.argmax(T_host_last))])
        t_sample_peak = float(t_last[int(np.argmax(T_sample_last))])
        assert t_sample_peak > t_host_peak, (
            f"Sample peak time ({t_sample_peak:.1f} s) should lag host peak time "
            f"({t_host_peak:.1f} s)."
        )


class TestRadauFallback:
    """Step 2 test 3 — verify the F6 stiffness mitigation. Stiff path
    is the insulation conductance class from Thermal_model.md §Coupling
    table (nodes 25→26 at g=0.001 W/K). Per the activation advisory,
    the stiffness fixture needs a small intermediate capacitance to
    keep the Jacobian stiffness ratio high enough that RK45 actually
    fails — a large intermediate thermal mass absorbs the fast dynamics
    and the test would pass under RK45."""

    def test_radau_fallback_triggers_on_stiff_path(self) -> None:
        # Small mid capacitance is essential — without it, the stiffness
        # ratio collapses and RK45 may converge correctly.
        C = np.array([0.001, 0.0001])  # J/K — small intermediate node  # noqa: N806
        G_sample_mid = 2.0  # W/K — warm-side (heater-bond class)  # noqa: N806
        G_mid_host = 0.001  # W/K — cold-side (insulation class)  # noqa: N806
        T_host_K = 310.0  # noqa: N806
        # τ_fast ≈ C_mid / G_warm = 0.0001 / 2.0 = 50 μs
        # τ_slow ≈ C_mid / G_cold = 0.0001 / 0.001 = 0.1 s
        # stiffness ratio ≈ 2000 → RK45 will not converge in finite time

        def rhs(t: float, T: np.ndarray) -> np.ndarray:  # noqa: ARG001, N803
            T_sample, T_mid = T  # noqa: N806
            q_sample = G_sample_mid * (T_mid - T_sample)
            q_mid = (
                G_sample_mid * (T_sample - T_mid)
                + G_mid_host * (T_host_K - T_mid)
            )
            return np.array([q_sample / C[0], q_mid / C[1]])

        T_init = np.array([305.0, 305.0])  # noqa: N806
        # t_span sized to thrash RK45 hard enough to exceed the nfev cap
        # while staying under pytest-timeout (30 s default in this repo).
        # Empirical (scipy 1.13): nfev scales linearly with t_span on a
        # stiff network — 100 s → 4.67M nfev, 10 s → ~467K nfev. Both
        # exceed the 16K cap for n_dynamic=2; the 10-s window is the
        # smaller of the two that still gives unambiguous thrashing.
        t_span = (0.0, 10.0)

        # F6 mitigation contract — empirical refinement.
        #
        # Original prediction (user advisory): scipy RK45 would return
        # `sol.success = False` on this fixture, providing a clean
        # fallback trigger. Empirical result on scipy 1.13: RK45
        # actually SUCCEEDS but with nfev ≈ 4.67M function evaluations
        # (≈ 21 s wall-clock on a 2-dynamic-node toy problem). scipy
        # only flips `sol.success` to False at the machine-precision
        # step floor (~1e8 stiffness ratio); the 2000× ratio in this
        # fixture is well below that.
        #
        # Corrected fallback condition (locked at step 2): the helper
        # treats `sol.success and sol.nfev > nfev_cap` as "thrashed"
        # and falls back to Radau anyway. The nfev cap defaults to
        # `n_dynamic * 8_000` — for n=2 that is 16_000; the empirical
        # 4.67M nfev is ~290× over cap, so the fallback fires reliably.
        sol_rk45 = solve_ivp(
            rhs, t_span, T_init, method="RK45", max_step=50_000.0
        )
        assert sol_rk45.success is True, (
            "Step 2 empirical contract: scipy RK45 succeeds-but-thrashes "
            "on this fixture rather than failing outright. If RK45 starts "
            "FAILING here, the F6 fallback condition (nfev-based) is no "
            "longer the operative path — the fixture needs revisiting."
        )
        assert sol_rk45.nfev > 200_000, (
            f"Expected RK45 to thrash (nfev >> 16K cap for n=2); got "
            f"nfev={sol_rk45.nfev}."
        )

        # Auto-fallback path: helper detects nfev > cap and switches
        # to Radau. method_used="Radau", rk45_completed=False, message
        # disambiguates "thrashed" from "failed" from "force_radau".
        result = _integrate_lumped_ode(rhs, T_init, t_span_s=t_span)
        assert result.method_used == "Radau"
        assert result.rk45_completed is False
        assert "thrashed" in result.rk45_message, (
            f"Expected 'thrashed' diagnostic; got {result.rk45_message!r}."
        )
        # Radau result physically reasonable: sample and mid should remain
        # bounded near host temperature (don't blow up, don't go negative).
        T_sample_final, T_mid_final = result.T_K[:, -1]  # noqa: N806
        assert 250.0 < T_sample_final < 350.0
        assert 250.0 < T_mid_final < 350.0


class TestIntegrationResultShape:
    """Step 2 test 4 — schema invariant on the private return shape.
    Locks the NamedTuple field order so step-4 wrappers don't drift."""

    def test_integration_result_field_order(self) -> None:
        from analyses.thermal_orbital import _IntegrationResult

        # Step 5 schema extension: `dense_sol` carries the scipy
        # OdeSolution interpolant when dense_output=True. Added to
        # support the cyclic-attenuation phase-lag test, which needs
        # a finer analysis grid than the Radau adaptive stepping
        # provides natively. §14.9.10 Refinement B exact-delta
        # assertion: the previous 5-field tuple is now 6 fields.
        assert _IntegrationResult._fields == (
            "t_s", "T_K", "method_used", "rk45_completed", "rk45_message",
            "dense_sol",
        )


# ──────────────────────────────────────────────────────────────────────
# P44B Bundle A step 3 — catalogue schema tests (unskipped from
# placeholder; load the YAML and assert structural invariants).
# ──────────────────────────────────────────────────────────────────────

from pathlib import Path

from analyses.thermal_orbital import (
    THERMAL_OPERATING_MODES,
    CouplingSet,
    NodeSet,
    load_coupling_params,
    load_node_params,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_NODE_YAML = _REPO_ROOT / "data" / "catalogue" / "thermal" / "node_params_m1.yaml"
_COUPLING_YAML = _REPO_ROOT / "data" / "catalogue" / "thermal" / "coupling_params_m1.yaml"


@pytest.fixture(scope="module")
def m1_nodes() -> NodeSet:
    return load_node_params(_NODE_YAML)


@pytest.fixture(scope="module")
def m1_couplings() -> CouplingSet:
    return load_coupling_params(_COUPLING_YAML)


class TestNodeParamsSchema:
    """Step 3 test 5 — 30-node catalogue schema invariants."""

    def test_node_count_is_30(self, m1_nodes: NodeSet) -> None:
        assert m1_nodes.n_total == 30

    def test_node_ids_are_1_through_30(self, m1_nodes: NodeSet) -> None:
        ids = sorted(n.id for n in m1_nodes.nodes)
        assert ids == list(range(1, 31))

    def test_exactly_one_boundary_node(self, m1_nodes: NodeSet) -> None:
        boundaries = m1_nodes.boundary_nodes
        assert len(boundaries) == 1
        assert boundaries[0].id == 30
        assert m1_nodes.n_dynamic == 29

    def test_only_node_30_has_null_cp(self, m1_nodes: NodeSet) -> None:
        for node in m1_nodes.nodes:
            if node.id == 30:
                assert node.cp_J_per_kgK is None
            else:
                assert node.cp_J_per_kgK is not None
                assert node.cp_J_per_kgK > 0.0

    def test_all_modes_declared_per_node(self, m1_nodes: NodeSet) -> None:
        for node in m1_nodes.nodes:
            declared_modes = {mp.mode for mp in node.internal_power_W_per_mode}
            assert declared_modes == set(THERMAL_OPERATING_MODES), (
                f"Node {node.id}: declared modes {declared_modes} != "
                f"expected {set(THERMAL_OPERATING_MODES)}"
            )

    def test_every_mode_entry_has_nonempty_power_source(
        self, m1_nodes: NodeSet
    ) -> None:
        """The D6 cp_source discipline applied to power: every ModePower
        must carry a non-empty annotation. This is the locked step-3
        invariant — no silent power conventions."""
        for node in m1_nodes.nodes:
            for mp in node.internal_power_W_per_mode:
                assert mp.power_source.strip(), (
                    f"Node {node.id} mode {mp.mode}: empty power_source. "
                    f"Every mode entry must name its derivation rule."
                )

    def test_every_node_has_nonempty_cp_source(self, m1_nodes: NodeSet) -> None:
        for node in m1_nodes.nodes:
            assert node.cp_source.strip(), f"Node {node.id}: empty cp_source"

    def test_power_W_in_mode_lookup_works(self, m1_nodes: NodeSet) -> None:
        # Node 17 (sensor suite PCB) is the "low" interpretation locked
        # at step 3 — HK power = 0.2 W (full nominal, not throttled).
        node_17 = m1_nodes.by_id(17)
        assert node_17.power_W_in_mode("HK") == 0.2
        assert node_17.power_W_in_mode("SAFE") == 0.2  # powered survival branch

        # Node 11 (imaging detector) is off in HK, on in science modes.
        node_11 = m1_nodes.by_id(11)
        assert node_11.power_W_in_mode("HK") == 0.0
        assert node_11.power_W_in_mode("SCI_L") == 0.6
        assert node_11.power_W_in_mode("SCI_H") == 0.6
        assert node_11.power_W_in_mode("SAFE") == 0.0


class TestCouplingTableCompleteness:
    """Step 3 test 6 — coupling table schema + invariants. Asserts the
    type-dispatch (conduction has low/high; radiation does not) is
    enforced by the loader, not accidental."""

    def test_total_count_is_45(self, m1_couplings: CouplingSet) -> None:
        assert len(m1_couplings.entries) == 45

    def test_conduction_count_is_35(self, m1_couplings: CouplingSet) -> None:
        assert len(m1_couplings.conduction_entries) == 35

    def test_radiation_count_is_10(self, m1_couplings: CouplingSet) -> None:
        assert len(m1_couplings.radiation_entries) == 10

    def test_no_orphan_node_references(
        self, m1_couplings: CouplingSet, m1_nodes: NodeSet
    ) -> None:
        node_ids = {n.id for n in m1_nodes.nodes}
        for entry in m1_couplings.entries:
            assert entry.from_node in node_ids, (
                f"Coupling {entry.from_node}→{entry.to_node}: "
                f"from_node {entry.from_node} not in NodeSet"
            )
            assert entry.to_node in node_ids, (
                f"Coupling {entry.from_node}→{entry.to_node}: "
                f"to_node {entry.to_node} not in NodeSet"
            )

    def test_conduction_entries_have_low_and_high(
        self, m1_couplings: CouplingSet
    ) -> None:
        for entry in m1_couplings.conduction_entries:
            assert entry.g_low_W_per_K is not None, (
                f"Conduction coupling {entry.from_node}→{entry.to_node}: "
                f"g_low missing"
            )
            assert entry.g_high_W_per_K is not None, (
                f"Conduction coupling {entry.from_node}→{entry.to_node}: "
                f"g_high missing"
            )
            assert (
                entry.g_low_W_per_K
                <= entry.g_nominal_W_per_K
                <= entry.g_high_W_per_K
            ), (
                f"Conduction coupling {entry.from_node}→{entry.to_node}: "
                f"nominal {entry.g_nominal_W_per_K} not within "
                f"[{entry.g_low_W_per_K}, {entry.g_high_W_per_K}]"
            )

    def test_radiation_entries_have_none_low_and_none_high(
        self, m1_couplings: CouplingSet
    ) -> None:
        """Step-3 schema invariant — radiation entries must NOT carry a
        g_low/g_high variant pair. The conductance_variant parameter on
        compute_thermal_margin only applies to conduction (per step-2
        user advisory). Loader enforces this by REJECTING radiation
        entries that declare g_low/g_high in the YAML."""
        for entry in m1_couplings.radiation_entries:
            assert entry.g_low_W_per_K is None, (
                f"Radiation coupling {entry.from_node}→{entry.to_node}: "
                f"unexpected g_low={entry.g_low_W_per_K}. Radiation has "
                f"no conductance variant — type-dispatch must be enforced."
            )
            assert entry.g_high_W_per_K is None

    def test_g_for_variant_correct_dispatch(
        self, m1_couplings: CouplingSet
    ) -> None:
        # Conduction: variant lookup returns the right field
        cond = m1_couplings.conduction_entries[0]
        assert cond.g_for_variant("nominal") == cond.g_nominal_W_per_K
        assert cond.g_for_variant("low") == cond.g_low_W_per_K
        assert cond.g_for_variant("high") == cond.g_high_W_per_K
        # Radiation: every variant returns nominal (no variant for radiation)
        rad = m1_couplings.radiation_entries[0]
        assert rad.g_for_variant("nominal") == rad.g_nominal_W_per_K
        assert rad.g_for_variant("low") == rad.g_nominal_W_per_K
        assert rad.g_for_variant("high") == rad.g_nominal_W_per_K

    def test_known_stiffness_path_present(
        self, m1_couplings: CouplingSet
    ) -> None:
        """The 25→26 through-insulation coupling at g=0.008 W/K nominal
        (0.002 W/K low) is the F6 stiffness driver. Confirm it's in the
        catalogue so step-4's Jacobian pre-check can find it."""
        match = next(
            (
                e
                for e in m1_couplings.conduction_entries
                if e.from_node == 25 and e.to_node == 26
            ),
            None,
        )
        assert match is not None
        assert match.g_nominal_W_per_K == 0.008
        assert match.g_low_W_per_K == 0.002


class TestLoaderRejectsBadSchema:
    """Step 3 test 7 — loader fail-fast on schema violations. Uses
    tmp_path to write minimal invalid catalogues and confirms the
    expected ValueError messages."""

    def test_radiation_with_g_low_rejected(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.yaml"
        bad.write_text(
            "couplings:\n"
            "  - from: 4\n    to: 24\n    coupling_type: radiation\n"
            "    g_nominal_W_per_K: 0.03\n    g_low_W_per_K: 0.01\n"  # invalid
            "    rationale: invalid radiation with low\n"
        )
        with pytest.raises(ValueError, match="must NOT.*declare g_low"):
            load_coupling_params(bad)

    def test_conduction_missing_high_rejected(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.yaml"
        bad.write_text(
            "couplings:\n"
            "  - from: 1\n    to: 3\n    coupling_type: conduction\n"
            "    g_nominal_W_per_K: 0.02\n    g_low_W_per_K: 0.01\n"  # missing high
            "    rationale: missing g_high\n"
        )
        with pytest.raises(ValueError, match="must declare g_low.*AND g_high"):
            load_coupling_params(bad)

    def test_node_missing_mode_rejected(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.yaml"
        # Node declares only 3 of 4 modes — loader must reject
        bad.write_text(
            "nodes:\n"
            "  - id: 1\n    name: test\n    physical_representation: t\n"
            "    mass_kg: 0.001\n    area_m2: 0.001\n    emissivity: 0.9\n"
            "    cp_J_per_kgK: 900.0\n    cp_source: test\n"
            "    internal_power_W_per_mode:\n"
            "      HK: {value_W: 0.0, power_source: t}\n"
            "      SCI_L: {value_W: 0.0, power_source: t}\n"
            "      SCI_H: {value_W: 0.0, power_source: t}\n"
            # SAFE missing!
        )
        with pytest.raises(ValueError, match="must declare all 4 modes"):
            load_node_params(bad)

    def test_empty_power_source_rejected(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.yaml"
        bad.write_text(
            "nodes:\n"
            "  - id: 1\n    name: test\n    physical_representation: t\n"
            "    mass_kg: 0.001\n    area_m2: 0.001\n    emissivity: 0.9\n"
            "    cp_J_per_kgK: 900.0\n    cp_source: test\n"
            "    internal_power_W_per_mode:\n"
            "      HK: {value_W: 0.0, power_source: ''}\n"  # empty!
            "      SCI_L: {value_W: 0.0, power_source: t}\n"
            "      SCI_H: {value_W: 0.0, power_source: t}\n"
            "      SAFE: {value_W: 0.0, power_source: t}\n"
        )
        with pytest.raises(ValueError, match="power_source must be non-empty"):
            load_node_params(bad)


# ──────────────────────────────────────────────────────────────────────
# P44B Bundle A step 4a — single-case driver smoke tests.
# Two steady-state cases (H1 hot, C1 cold) + one unpowered transient
# (D2). The cyclic-attenuation + conductance-variant + frozen-output
# regression + thermal-margin aggregation tests land at step 4b/5.
# ──────────────────────────────────────────────────────────────────────

from analyses.thermal_orbital import (
    _STANDARD_CASES,
    LumpedThermalResult,
    StandardCase,
    compute_orbital_thermal,
)


def _case_by_id(case_id: str) -> StandardCase:
    return next(c for c in _STANDARD_CASES if c.case_id == case_id)


class TestStandardCasesShape:
    """Step 4a sanity — the _STANDARD_CASES tuple is the catalogue of
    nine cases from Thermal_model.md §First cases. Verify the shape
    matches the plan deliverable."""

    def test_nine_cases(self) -> None:
        assert len(_STANDARD_CASES) == 9

    def test_case_ids_match_thermal_model_md(self) -> None:
        expected = {"H1", "H2", "C1", "C2", "X1", "X2", "X3", "D1", "D2"}
        actual = {c.case_id for c in _STANDARD_CASES}
        assert actual == expected

    def test_cyclic_cases_have_amplitude(self) -> None:
        for case in _STANDARD_CASES:
            if case.case_id in ("X1", "X2", "X3"):
                assert case.host_profile.amplitude_K > 0.0
                assert case.host_profile.period_s == 5400.0  # 90-min orbit
            else:
                assert case.host_profile.amplitude_K == 0.0

    def test_safe_mode_cases_disable_heater(self) -> None:
        # H2 (SAFE), C2 (SAFE unpowered), D2 (unpowered) — heater disabled.
        # D1 (HK, powered dwell) — heater enabled.
        # All other steady/cyclic cases have heater enabled.
        for case in _STANDARD_CASES:
            if case.case_id in ("H2", "C2", "D2"):
                assert not case.heater_enabled, case.case_id
            else:
                assert case.heater_enabled, case.case_id


class TestSteadyHotCaseH1:
    """Step 4a test 1 — H1 hot operational steady state. Host at +40°C
    (313.15 K), heater enabled, SCI_H mode (7.1 W internal dissipation).
    Heater should rarely fire because the host already exceeds setpoint.

    P44B step-4a programme finding (documented as a smoke-test side
    effect, NOT a test failure):

      Empirical result on the M1 first-pass-scoping catalogue:
        sample = 340.52 K (= 67°C), heater duty = 0.0014.

      Per Thermal_model.md §Case H1: "If heater duty goes to zero and
      the sample still sits above limit, the architecture is hot-case
      limited." The model is reporting exactly that — the actuator
      → fluidics → chamber-base back-leakage chain (G_20-5 = 0.15 W/K)
      delivers ~1.6 W of actuator dissipation into the chamber while
      G_5-22 = 0.12 W/K limits the escape route to the frame/host. The
      27 K lift above host is a programme-level signal, not an integrator
      bug. The test bounds are widened to bracket the catalogue's actual
      output rather than asserting an architecture closure that the
      M1 first-pass-scoping values do not deliver."""

    def test_steady_hot_case_H1(
        self, m1_nodes: NodeSet, m1_couplings: CouplingSet
    ) -> None:
        case = _case_by_id("H1")
        result = compute_orbital_thermal(
            case, m1_nodes, m1_couplings, force_radau=True
        )

        assert isinstance(result, LumpedThermalResult)
        assert result.case_id == "H1"
        assert result.method_used == "Radau"  # force_radau=True
        assert result.assumption_class == "phase_a_control_approximation"

        # Physics: heater barely fires (sample is already above setpoint
        # from host + internal dissipation).
        assert result.heater_duty_fraction < 0.05, (
            f"H1: expected near-zero heater duty in hot operational case; "
            f"got {result.heater_duty_fraction:.4f}."
        )

        # Sample mean final temperature physically bounded.
        # Lower: 305 K (sample cannot be cooler than host minus a few K).
        # Upper: 360 K — generous bracket that allows the catalogue's
        # ~340 K hot-case-limit finding to surface without triggering a
        # spurious test failure. A future programme-closure test (step
        # 5 or later) would assert a tighter biology-limit (~313 K)
        # bound which the M1 catalogue would currently FAIL — that's
        # the architectural finding the funnel will report.
        assert 305.0 < result.t_sample_mean_final_K < 360.0, (
            f"H1: sample mean final {result.t_sample_mean_final_K:.2f} K "
            f"out of physically-plausible bounds [305, 360]."
        )


class TestSteadyColdCaseC1:
    """Step 4a test 2 — C1 cold operational steady state. Host at 0°C
    (273.15 K) with biology setpoint at +37°C. Heater enabled — this is
    the heater-sizing case per §Case C1. Sample mean should hold near
    setpoint (heater compensates) with significant duty fraction."""

    def test_steady_cold_case_C1(
        self, m1_nodes: NodeSet, m1_couplings: CouplingSet
    ) -> None:
        case = _case_by_id("C1")
        result = compute_orbital_thermal(
            case, m1_nodes, m1_couplings, force_radau=True
        )

        assert result.case_id == "C1"
        assert result.method_used == "Radau"

        # Physics: heater must work hard to hold sample near setpoint
        # against the cold host. Significant duty fraction expected.
        assert result.heater_duty_fraction > 0.2, (
            f"C1: expected non-trivial heater duty in cold operational "
            f"case; got {result.heater_duty_fraction:.3f}."
        )

        # Sample mean held near setpoint. The exact final depends on
        # heater capacity vs. cold-host pull, but it should not drift
        # far below setpoint (heater compensates).
        assert 300.0 < result.t_sample_mean_final_K < 315.0, (
            f"C1: sample mean final {result.t_sample_mean_final_K:.2f} K "
            f"out of expected bounds [300, 315]."
        )


class TestUnpoweredD2Survival:
    """Step 4a test 3 — D2 unpowered cold dwell. Host at -10°C (263.15 K)
    with heater disabled. Over 4 hours, sample cools toward host.
    Heater duty fraction must be exactly zero."""

    def test_unpowered_D2_survival(
        self, m1_nodes: NodeSet, m1_couplings: CouplingSet
    ) -> None:
        case = _case_by_id("D2")
        result = compute_orbital_thermal(
            case, m1_nodes, m1_couplings, force_radau=True
        )

        assert result.case_id == "D2"
        assert result.method_used == "Radau"
        assert result.heater_duty_fraction == 0.0, (
            f"D2: heater disabled — duty fraction must be exactly 0.0; "
            f"got {result.heater_duty_fraction}."
        )

        # Physics: with heater off, sample cools below setpoint. After
        # 4 hours (14400 s) with a cold host -10°C and the lumped
        # insulation, the sample must NOT still be at the initial
        # 310.15 K — some cooling must have occurred.
        assert result.t_sample_mean_final_K < _case_by_id("D2").initial_T_K - 1.0, (
            f"D2: sample should cool below initial (310.15 K) over 4 h "
            f"with heater off; got final {result.t_sample_mean_final_K:.2f} K."
        )


# ──────────────────────────────────────────────────────────────────────
# P44B Bundle A step 4b — multi-case aggregator tests.
# Two tests cover the locked step-4b contracts: 9-case aggregation +
# D3 PENDING-band semantics. The remaining step-5 tests
# (cyclic attenuation, conductance variant, frozen-output regression,
# import-linter) stay placeholdered until their fixtures land.
# ──────────────────────────────────────────────────────────────────────

from analyses.thermal_orbital import ThermalMarginResult, compute_thermal_margin

# Programme requirement: 37 °C ± 1 K biology tolerance. Locked at
# step 4b authorisation.
_BIOLOGY_HOT_LIMIT_K = 311.15
_BIOLOGY_COLD_LIMIT_K = 309.15
_BIOLOGY_LIMITS_SOURCE = "programme requirement: 37 °C ± 1 K tolerance"


class TestThermalMarginAggregation:
    """Step 4b test — full 9-case sweep produces a populated
    ThermalMarginResult with the locked schema.

    M1 first-pass-scoping catalogue empirical findings (locked at
    step 4b authorisation as the regulatorily-readable signal the
    funnel will report):

      8 of 9 cases violate biology compliance against ±1 K limits.
      Only D1 (powered launch-delay dwell) passes (+0.64 K margin).

      The architecture exhibits a TWO-SIDED failure:

        Hot-side worst:  H1  at -29.37 K  (architecture hot-case
                                            limited — heater duty
                                            ≈ 0; sample driven
                                            340 K by actuator/
                                            electronics dissipation
                                            through the
                                            G_20-5 = 0.15 W/K chain)

        Cold-side worst: C2  at -44.15 K  (unpowered cold survival
                                            — sample cools to near-
                                            host -10 °C over 8 h with
                                            no thermal mass or
                                            insulation to slow the
                                            cooldown)

      worst_case_id is C2 (-44.15) because the cold violation
      exceeds the hot violation in magnitude. But the component
      fields preserve the hot-side finding so the funnel can
      report BOTH: an architecture that cannot shed internal heat
      when operating AND cannot retain it when unpowered. A
      reviewer seeing only the cold scalar might prescribe
      "more insulation" — which would make H1 worse. The two-sided
      reporting prevents that misdiagnosis.

      Per the §14.9.6 P44B reporting precision (locked at step 4b):
      components aggregate INDEPENDENTLY across cases, so
      thermal_margin_hot_K can be driven by H1 while
      thermal_margin_cold_K is driven by C2."""

    def test_thermal_margin_aggregation(
        self, m1_nodes: NodeSet, m1_couplings: CouplingSet
    ) -> None:
        result = compute_thermal_margin(
            m1_nodes,
            m1_couplings,
            _BIOLOGY_HOT_LIMIT_K,
            _BIOLOGY_COLD_LIMIT_K,
            _BIOLOGY_LIMITS_SOURCE,
            uncertainty_pct={
                "host_provision_pct": None,
                "dissipation_pct": None,
                "conduction_coefficient_pct": None,
            },
        )

        assert isinstance(result, ThermalMarginResult)

        # All 9 standard cases present.
        assert len(result.case_results) == 9
        case_ids = {r.case_id for r in result.case_results}
        assert case_ids == {
            "H1", "H2", "C1", "C2", "X1", "X2", "X3", "D1", "D2",
        }

        # Stiffness pre-check fired: M1 ratio ~10,000 >> 100 → Radau forced.
        assert result.stiffness_ratio > 100.0, (
            f"Expected M1 stiffness ratio > 100; got {result.stiffness_ratio:.1f}"
        )
        assert result.force_radau_used is True
        for r in result.case_results:
            assert r.method_used == "Radau"

        # Two-sided margin schema: components AND summary.
        assert isinstance(result.thermal_margin_hot_K, float)
        assert isinstance(result.thermal_margin_cold_K, float)
        assert result.thermal_margin_K == min(
            result.thermal_margin_hot_K, result.thermal_margin_cold_K
        )

        # Both sides of the architecture fail severely on the M1
        # first-pass-scoping catalogue against ±1 K limits.
        assert result.thermal_margin_hot_K < -25.0, (
            f"Hot side: expected severe violation (H1 ~ -29 K) on M1 "
            f"catalogue; got thermal_margin_hot_K = "
            f"{result.thermal_margin_hot_K:.2f} K."
        )
        assert result.thermal_margin_cold_K < -40.0, (
            f"Cold side: expected severe violation (C2 ~ -44 K) on M1 "
            f"catalogue; got thermal_margin_cold_K = "
            f"{result.thermal_margin_cold_K:.2f} K."
        )

        # Worst case is one of the unpowered cooldown cases (C2 or D2).
        # Both produce cold-margin ~ -42 to -44 K — close enough that
        # either could dominate under solver-tolerance jitter; we accept
        # either as the empirical M1 finding.
        assert result.worst_case_id in {"C2", "D2"}, (
            f"M1 worst case expected to be unpowered cold survival "
            f"(C2 or D2); got {result.worst_case_id!r}."
        )

        # Biology compliance fails — 8 of 9 cases violate against
        # ±1 K limits on the M1 catalogue.
        assert result.biology_compliance_pass is False

        # Limits stored on result + source declared.
        assert result.biology_hot_limit_K == _BIOLOGY_HOT_LIMIT_K
        assert result.biology_cold_limit_K == _BIOLOGY_COLD_LIMIT_K
        assert result.biology_limits_source == _BIOLOGY_LIMITS_SOURCE

        # Wall-clock under G2 budget (30 s). Empirical: ~0.8-1.0 s for
        # the full 9-case sweep with force_radau=True.
        assert result.total_wall_clock_s < 30.0, (
            f"Total wall clock {result.total_wall_clock_s:.2f} s "
            f"exceeds G2 budget of 30 s."
        )

        # Assumption class marker on aggregate result.
        assert result.assumption_class == "phase_a_control_approximation"


class TestUncertaintyBandSign:
    """Step 4b test — D3 PENDING-band invariant. When any of the three
    P32 thermal `_pct` sigmas is null (current state of
    uncertainty_models.yaml), the result must carry band_low=None,
    band_high=None, band_status='PENDING'. When sigmas populate, the
    band is symmetric around the nominal margin."""

    def test_band_pending_when_all_sigmas_null(
        self, m1_nodes: NodeSet, m1_couplings: CouplingSet
    ) -> None:
        with pytest.warns(UserWarning, match="UQ band is PENDING"):
            result = compute_thermal_margin(
                m1_nodes,
                m1_couplings,
                _BIOLOGY_HOT_LIMIT_K,
                _BIOLOGY_COLD_LIMIT_K,
                _BIOLOGY_LIMITS_SOURCE,
                uncertainty_pct={
                    "host_provision_pct": None,
                    "dissipation_pct": None,
                    "conduction_coefficient_pct": None,
                },
            )
        # D3 invariant — explicit declared absence, never zero-width.
        assert result.band_low is None
        assert result.band_high is None
        assert result.band_status == "PENDING"

    def test_band_pending_when_any_sigma_null(
        self, m1_nodes: NodeSet, m1_couplings: CouplingSet
    ) -> None:
        """Even one null sigma forces PENDING — no partial-coverage
        zero-width pseudo-bands."""
        with pytest.warns(UserWarning, match="UQ band is PENDING"):
            result = compute_thermal_margin(
                m1_nodes,
                m1_couplings,
                _BIOLOGY_HOT_LIMIT_K,
                _BIOLOGY_COLD_LIMIT_K,
                _BIOLOGY_LIMITS_SOURCE,
                uncertainty_pct={
                    "host_provision_pct": 0.10,
                    "dissipation_pct": None,  # one null is enough
                    "conduction_coefficient_pct": 0.15,
                },
            )
        assert result.band_low is None
        assert result.band_high is None
        assert result.band_status == "PENDING"

    def test_band_pending_when_uncertainty_pct_none(
        self, m1_nodes: NodeSet, m1_couplings: CouplingSet
    ) -> None:
        """Passing `uncertainty_pct=None` (default) also produces
        PENDING — no silent zero-uncertainty assumption."""
        with pytest.warns(UserWarning, match="UQ band is PENDING"):
            result = compute_thermal_margin(
                m1_nodes,
                m1_couplings,
                _BIOLOGY_HOT_LIMIT_K,
                _BIOLOGY_COLD_LIMIT_K,
                _BIOLOGY_LIMITS_SOURCE,
            )
        assert result.band_status == "PENDING"

    def test_band_populated_when_sigmas_complete(
        self, m1_nodes: NodeSet, m1_couplings: CouplingSet
    ) -> None:
        result = compute_thermal_margin(
            m1_nodes,
            m1_couplings,
            _BIOLOGY_HOT_LIMIT_K,
            _BIOLOGY_COLD_LIMIT_K,
            _BIOLOGY_LIMITS_SOURCE,
            uncertainty_pct={
                "host_provision_pct": 0.10,
                "dissipation_pct": 0.10,
                "conduction_coefficient_pct": 0.15,
            },
        )
        assert result.band_low is not None
        assert result.band_high is not None
        assert result.band_low < result.thermal_margin_K
        assert result.band_high > result.thermal_margin_K
        assert result.band_status == "NOMINAL"  # nominal conductance variant


# ──────────────────────────────────────────────────────────────────────
# P44B Bundle A step 5 — physics signatures + frozen-output regression.
# Three tests close the final coverage gaps. The import-linter
# placeholder is removed entirely — that concern is enforced by the
# pyproject.toml contract added at Bundle B closer (using the project's
# standard `lint-imports` toolchain, not a bespoke AST inspector inside
# pytest).
# ──────────────────────────────────────────────────────────────────────

import json


class TestCyclicX1Attenuation:
    """Step 5 test 1 — verify the X1 90-min cyclic host produces a
    physically-correct attenuation + phase-lag signature on the sample.
    These are the two diagnostic quantities that any thermal-mass /
    insulation analysis depends on (per Thermal_model.md §What to look
    for: "average sample temperature, ... host-following gain
    ΔT_sample/ΔT_host").

    Uses the dense_output interpolant per step-5 advisory: Radau's
    adaptive stepping is optimised for stability, not temporal
    resolution, so argmax on the production t_eval grid would give
    noisy peak-time measurements. The interpolant is evaluated on a
    1-minute grid over the final orbit (91 samples × 60 s = 5400 s)
    which guarantees stable phase-lag detection."""

    def test_cyclic_X1_attenuation(
        self, m1_nodes: NodeSet, m1_couplings: CouplingSet
    ) -> None:
        case = _case_by_id("X1")
        result = compute_orbital_thermal(
            case,
            m1_nodes,
            m1_couplings,
            force_radau=True,
            dense_output=True,  # need the interpolant for stable phase lag
        )

        assert result.dense_sol is not None, (
            "dense_output=True must populate result.dense_sol"
        )
        assert result.case_id == "X1"

        # Dense analysis grid over the FINAL orbit only (let the
        # 4-orbit transient decay away). 1-minute spacing → 91 samples
        # over 5400 s (90 min).
        orbit_period_s = case.host_profile.period_s
        t_end = case.duration_s
        t_grid = np.linspace(t_end - orbit_period_s, t_end, 91)

        # Evaluate the interpolant on the dense grid.
        T_dense = result.dense_sol(t_grid)  # shape (n_dynamic, 91)  # noqa: N806

        # Sample mean trajectory over the final orbit (nodes 1 and 2
        # are the biology cores; dynamic_node_ids[0:2]).
        node_ids = result.dynamic_node_ids
        idx_1 = node_ids.index(1)
        idx_2 = node_ids.index(2)
        sample_mean_final_orbit = 0.5 * (T_dense[idx_1] + T_dense[idx_2])

        # Host trajectory on the same grid.
        host_T = np.array([case.host_profile.T_K(t) for t in t_grid])  # noqa: N806

        # ── Physics signature 1: attenuation ─────────────────────────
        # Sample peak-to-trough amplitude must be less than host
        # peak-to-trough amplitude. Host swing is ±10 K (X1 spec) =
        # 20 K p2p. Catalogue empirics from step 4b: sample swing is
        # roughly 6.4 K p2p (already well below host).
        sample_p2p = float(sample_mean_final_orbit.max() - sample_mean_final_orbit.min())
        host_p2p = float(host_T.max() - host_T.min())
        # Host p2p ~ 20 K. Sanity-check it's in the right ballpark.
        assert 19.0 < host_p2p < 21.0, (
            f"X1 host p2p amplitude should be ~20 K (±10 K mean swing); "
            f"got {host_p2p:.2f} K."
        )
        # Sample attenuation: must be strictly less than host swing.
        assert sample_p2p < host_p2p, (
            f"X1: sample peak-to-trough ({sample_p2p:.2f} K) should be "
            f"attenuated below host peak-to-trough ({host_p2p:.2f} K)."
        )
        # Stronger attenuation check: thermal mass + insulation should
        # produce at least 2× attenuation at 30 nodes M1 fidelity.
        assert sample_p2p < host_p2p / 2.0, (
            f"X1: sample p2p {sample_p2p:.2f} K vs host p2p {host_p2p:.2f} K — "
            f"attenuation factor < 2× suggests thermal coupling is too tight."
        )

        # ── Physics signature 2: phase lag ───────────────────────────
        # Sample peak occurs LATER in time than host peak. Both are
        # in the final orbit; argmax gives an integer sample index.
        # At 60-s grid spacing, phase resolution is ±60 s — well below
        # the ~5400-s orbit period and well below the typical lag
        # magnitude for a thermal-mass-dominated chain (multi-hundred-
        # second lag expected).
        t_host_peak = float(t_grid[int(np.argmax(host_T))])
        t_sample_peak = float(t_grid[int(np.argmax(sample_mean_final_orbit))])
        phase_lag_s = t_sample_peak - t_host_peak
        assert phase_lag_s > 0.0, (
            f"X1: sample peak time ({t_sample_peak:.0f} s) should lag "
            f"host peak time ({t_host_peak:.0f} s); got lag = "
            f"{phase_lag_s:.0f} s."
        )


class TestConductanceVariantLowIsHarder:
    """Step 5 test 2 — confirm the hot-case-limited M1 architecture
    gets WORSE under conductance_variant='low'. Locked at step 4b
    user advisory: 'the worst variant for a hot-case-limited
    architecture is always conductance_variant="low" (lower
    conductance = less heat rejection = higher sample temperature).'

    Single assertion: the low-variant hot margin is strictly more
    negative than the nominal-variant hot margin. Both run the full
    9-case sweep — wall-clock ~2 s combined."""

    def test_conductance_variant_low_is_harder(
        self, m1_nodes: NodeSet, m1_couplings: CouplingSet
    ) -> None:
        nominal = compute_thermal_margin(
            m1_nodes,
            m1_couplings,
            _BIOLOGY_HOT_LIMIT_K,
            _BIOLOGY_COLD_LIMIT_K,
            _BIOLOGY_LIMITS_SOURCE,
            conductance_variant="nominal",
            uncertainty_pct={
                "host_provision_pct": None,
                "dissipation_pct": None,
                "conduction_coefficient_pct": None,
            },
        )
        low = compute_thermal_margin(
            m1_nodes,
            m1_couplings,
            _BIOLOGY_HOT_LIMIT_K,
            _BIOLOGY_COLD_LIMIT_K,
            _BIOLOGY_LIMITS_SOURCE,
            conductance_variant="low",
            uncertainty_pct={
                "host_provision_pct": None,
                "dissipation_pct": None,
                "conduction_coefficient_pct": None,
            },
        )

        # Low conductance variant = less heat rejection = higher
        # sample max = more-negative hot margin (worse).
        assert low.thermal_margin_hot_K < nominal.thermal_margin_hot_K, (
            f"Low variant should be harder for hot-case-limited M1: "
            f"nominal hot margin = {nominal.thermal_margin_hot_K:.2f} K, "
            f"low hot margin = {low.thermal_margin_hot_K:.2f} K. "
            f"Expected low < nominal (more negative)."
        )


# Frozen-output regression — generate-and-check pattern. The
# fixtures live in tests/fixtures/thermal/<case_id>.json with the
# scalars listed below. Tolerance: 0.1 K on temperature scalars,
# 0.01 absolute on heater_duty_fraction.
_THERMAL_FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "thermal"
_FROZEN_FIXTURE_FIELDS: tuple[str, ...] = (
    "case_id",
    "t_sample_mean_final_K",
    "t_sample_max_K",
    "t_sample_min_K",
    "heater_duty_fraction",
    "method_used",
)
_TEMP_TOL_K = 0.1
_DUTY_TOL = 0.01


def _result_to_fixture(result: "LumpedThermalResult") -> dict[str, float | str]:
    return {
        "case_id": result.case_id,
        "t_sample_mean_final_K": round(result.t_sample_mean_final_K, 4),
        "t_sample_max_K": round(result.t_sample_max_K, 4),
        "t_sample_min_K": round(result.t_sample_min_K, 4),
        "heater_duty_fraction": round(result.heater_duty_fraction, 6),
        "method_used": result.method_used,
    }


@pytest.mark.slow
class TestFrozenOutputs:
    """Step 5 test 3 — frozen-output regression on all 9 cases.

    The 9 fixtures lock the M1 first-pass-scoping baseline (sample
    final / max / min + heater duty fraction + integration method)
    at the values produced by Bundle A step 4b on scipy 1.13 /
    numpy 1.26. Future refactors of the integrator or RHS closure
    must preserve these scalars within tolerance (0.1 K on
    temperatures, 0.01 on duty).

    Marked @pytest.mark.slow so CI can skip during rapid-iteration
    runs (per F6 + step 5 user advisory). Wall-clock: ~1.0 s for
    the full sweep.

    To regenerate the fixtures (only when an intentional output
    change has been authorised under §14.9.10 Refinement B): delete
    the JSON files in tests/fixtures/thermal/ and re-run this test.
    The fail-with-missing-fixture branch writes the current results
    back to disk and the next run will pass."""

    def test_frozen_outputs(
        self, m1_nodes: NodeSet, m1_couplings: CouplingSet
    ) -> None:
        margin_result = compute_thermal_margin(
            m1_nodes,
            m1_couplings,
            _BIOLOGY_HOT_LIMIT_K,
            _BIOLOGY_COLD_LIMIT_K,
            _BIOLOGY_LIMITS_SOURCE,
            uncertainty_pct={
                "host_provision_pct": None,
                "dissipation_pct": None,
                "conduction_coefficient_pct": None,
            },
        )

        missing_fixtures: list[str] = []
        regression_failures: list[str] = []

        for case_result in margin_result.case_results:
            fixture_path = _THERMAL_FIXTURE_DIR / f"{case_result.case_id}.json"
            current = _result_to_fixture(case_result)

            if not fixture_path.exists():
                # Regenerate path — write the current result, flag for
                # the test to fail. The next run will pass against the
                # newly-written baseline.
                _THERMAL_FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
                fixture_path.write_text(json.dumps(current, indent=2) + "\n")
                missing_fixtures.append(case_result.case_id)
                continue

            frozen = json.loads(fixture_path.read_text())

            # case_id and method_used are categorical — exact match
            assert frozen["case_id"] == current["case_id"]
            if frozen["method_used"] != current["method_used"]:
                regression_failures.append(
                    f"{case_result.case_id}: method changed "
                    f"{frozen['method_used']!r} → {current['method_used']!r}"
                )

            for field, tol in (
                ("t_sample_mean_final_K", _TEMP_TOL_K),
                ("t_sample_max_K", _TEMP_TOL_K),
                ("t_sample_min_K", _TEMP_TOL_K),
                ("heater_duty_fraction", _DUTY_TOL),
            ):
                delta = abs(float(current[field]) - float(frozen[field]))
                if delta > tol:
                    regression_failures.append(
                        f"{case_result.case_id}.{field}: "
                        f"frozen={frozen[field]} current={current[field]} "
                        f"|Δ|={delta:.4f} > tol={tol}"
                    )

        if missing_fixtures:
            pytest.fail(
                f"Missing fixtures regenerated: {missing_fixtures}. "
                f"Re-run the test to validate against the new baseline."
            )
        if regression_failures:
            pytest.fail(
                "Frozen-output regression failures:\n  "
                + "\n  ".join(regression_failures)
            )
