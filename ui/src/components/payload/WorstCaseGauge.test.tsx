import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { WorstCaseGauge } from "./WorstCaseGauge";

describe("WorstCaseGauge", () => {
  it("renders legend groups, overview figure, and calls selection callback", () => {
    const onSelectCase = vi.fn();
    render(
      <WorstCaseGauge
        cases={[
          {
            case_id: "H1",
            name: "Steady hot operational",
            powered: true,
            operating_mode: "SCIENCE",
            heater_enabled: true,
            host_env_c: 42,
            host_env_amplitude_k: null,
            host_env_period_min: null,
            host_eq_sunlit_c: null,
            host_eq_eclipse_c: null,
            orbit_altitude_km: 550,
            inclination_deg: 45,
            beta_deg: null,
            attitude: null,
            eclipse_fraction: null,
            host_profile_source: "asserted_profile",
            source: "asserted_profile",
            assumption_class: "rung0_asserted_profile",
            provider_kind: null,
            boundary_source: "asserted_profile",
            host_authority_state: null,
            fidelity_method: "asserted_profile",
            fidelity_rung: "rung 0",
            regime: "hot",
            situation: "Powered hot operational case.",
            tier_applied: "science_quality",
            sample_min_c: 35,
            sample_max_c: 67,
            final_mean_c: 60,
            heater_duty_fraction: 0,
            time_to_limit_h: 0.2,
            binds: "hot",
            tier_min_c: 35,
            tier_max_c: 39,
            margin_k: -28,
            hot_margin_k: -28,
            cold_margin_k: 0.1,
            simulated_duration_h: 8,
            no_crossing_within_simulated: false,
          },
          {
            case_id: "C2",
            name: "Steady cold survival",
            powered: false,
            operating_mode: "SAFE",
            heater_enabled: false,
            host_env_c: -10,
            host_env_amplitude_k: null,
            host_env_period_min: null,
            host_eq_sunlit_c: null,
            host_eq_eclipse_c: null,
            orbit_altitude_km: 550,
            inclination_deg: 45,
            beta_deg: null,
            attitude: null,
            eclipse_fraction: null,
            host_profile_source: "asserted_profile",
            source: "asserted_profile",
            assumption_class: "rung0_asserted_profile",
            provider_kind: null,
            boundary_source: "asserted_profile",
            host_authority_state: null,
            fidelity_method: "asserted_profile",
            fidelity_rung: "rung 0",
            regime: "cold",
            situation: "Unpowered cold steady-state endpoint.",
            tier_applied: "survival",
            sample_min_c: -8,
            sample_max_c: 37,
            final_mean_c: -8,
            heater_duty_fraction: 0,
            time_to_limit_h: null,
            binds: "cold",
            tier_min_c: 31,
            tier_max_c: 43,
            margin_k: -43,
            hot_margin_k: 6,
            cold_margin_k: -43,
            simulated_duration_h: 8,
            no_crossing_within_simulated: true,
          },
        ]}
        onSelectCase={onSelectCase}
      />,
    );

    expect(screen.getByTestId("worst-case-gauge")).toBeInTheDocument();
    expect(screen.getByTestId("worst-case-gauge-legend")).toBeInTheDocument();
    expect(screen.getByTestId("worst-case-gauge-figure")).toBeInTheDocument();
    expect(screen.getByText("Hot")).toBeInTheDocument();
    expect(screen.getByText("Cold")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /h1/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /c2/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /h1/i }));
    expect(onSelectCase).toHaveBeenCalledTimes(1);
    expect(onSelectCase.mock.calls[0][0].case_id).toBe("H1");
  });

  it("renders transient focus plot when a case is selected", () => {
    render(
      <WorstCaseGauge
        selectedCaseId="C2"
        cases={[
          {
            case_id: "C2",
            name: "Steady cold survival",
            powered: false,
            operating_mode: "SAFE",
            heater_enabled: false,
            host_env_c: -10,
            host_env_amplitude_k: null,
            host_env_period_min: null,
            host_eq_sunlit_c: null,
            host_eq_eclipse_c: null,
            orbit_altitude_km: 550,
            inclination_deg: 45,
            beta_deg: null,
            attitude: null,
            eclipse_fraction: null,
            host_profile_source: "asserted_profile",
            source: "asserted_profile",
            assumption_class: "rung0_asserted_profile",
            provider_kind: null,
            boundary_source: "asserted_profile",
            host_authority_state: null,
            fidelity_method: "asserted_profile",
            fidelity_rung: "rung 0",
            regime: "cold",
            situation: "Unpowered cold steady-state endpoint.",
            tier_applied: "survival",
            sample_min_c: -8,
            sample_max_c: 37,
            final_mean_c: -8,
            heater_duty_fraction: 0,
            time_to_limit_h: 0.2,
            binds: "cold",
            tier_min_c: 31,
            tier_max_c: 43,
            margin_k: -43,
            hot_margin_k: 6,
            cold_margin_k: -43,
            simulated_duration_h: 8,
            no_crossing_within_simulated: false,
          },
        ]}
        transient={{
          case_id: "C2",
          tier_applied: "survival",
          tier_min_c: 31,
          tier_max_c: 43,
          time_to_limit_h: 0.2,
          simulated_duration_h: 8,
          crossing_side: "cold",
          crossing_temp_c: 31,
          t_h: [0, 1, 2],
          sample_c: [37, 32, 30],
        }}
      />,
    );

    expect(screen.getByTestId("thermal-transient-plot")).toBeInTheDocument();
    expect(screen.getByText(/focus c2/i)).toBeInTheDocument();
    expect(screen.getByText(/boundary provider/i)).toBeInTheDocument();
    expect(screen.getByText(/source: asserted_profile/i)).toBeInTheDocument();
  });

  it("renders provider provenance notes for host-regulated fallback and free-surface sourced optics", () => {
    const { rerender } = render(
      <WorstCaseGauge
        selectedCaseId="H1"
        cases={[
          {
            case_id: "H1",
            name: "Steady hot operational",
            powered: true,
            operating_mode: "SCI_H",
            heater_enabled: true,
            host_env_c: 28,
            host_env_amplitude_k: 5,
            host_env_period_min: 92,
            host_eq_sunlit_c: 65,
            host_eq_eclipse_c: -5,
            orbit_altitude_km: 550,
            inclination_deg: 45,
            beta_deg: 8,
            attitude: "sun_pointing",
            eclipse_fraction: 0.31,
            host_profile_source: "asserted_profile",
            source: "host_interface_asserted_fallback",
            assumption_class: "rung1_analytic_orbital_flux",
            provider_kind: "host_regulated",
            boundary_source: "host_interface_asserted_fallback",
            host_authority_state: "open",
            fidelity_method: "analytic_orbital_flux",
            fidelity_rung: "rung 1",
            regime: "hot",
            situation: "Powered hot operational case.",
            tier_applied: "science_quality",
            sample_min_c: 35,
            sample_max_c: 45,
            final_mean_c: 40,
            heater_duty_fraction: 0,
            time_to_limit_h: 0.2,
            binds: "hot",
            tier_min_c: 35,
            tier_max_c: 39,
            margin_k: -6,
            hot_margin_k: -6,
            cold_margin_k: 4,
            simulated_duration_h: 8,
            no_crossing_within_simulated: false,
          },
        ]}
        transient={{
          case_id: "H1",
          tier_applied: "science_quality",
          tier_min_c: 35,
          tier_max_c: 39,
          time_to_limit_h: 0.2,
          simulated_duration_h: 8,
          crossing_side: "hot",
          crossing_temp_c: 39,
          t_h: [0, 1, 2],
          sample_c: [37, 41, 44],
        }}
      />,
    );

    expect(screen.getByText(/provider: host_regulated/i)).toBeInTheDocument();
    expect(screen.getByText(/source: host_interface_asserted_fallback/i)).toBeInTheDocument();
    expect(
      screen.getByText(/host icd range unsourced; case falls back to asserted interface profile/i),
    ).toBeInTheDocument();
    expect(screen.getByTestId("representative-geometry-figure")).toBeInTheDocument();
    expect(screen.getByText(/eclipse fraction/i)).toBeInTheDocument();
    expect(screen.getByText(/representative — not a computed orbit/i)).toBeInTheDocument();

    rerender(
      <WorstCaseGauge
        selectedCaseId="H1"
        cases={[
          {
            case_id: "H1",
            name: "Steady hot operational",
            powered: true,
            operating_mode: "SCI_H",
            heater_enabled: true,
            host_env_c: 52,
            host_env_amplitude_k: 12,
            host_env_period_min: 92,
            host_eq_sunlit_c: 68,
            host_eq_eclipse_c: 12,
            orbit_altitude_km: 550,
            inclination_deg: 45,
            beta_deg: 18,
            attitude: "sun_pointing",
            eclipse_fraction: 0.28,
            host_profile_source: "analytic_orbital_flux",
            source: "free_surface_flux_radiator",
            assumption_class: "rung1_analytic_orbital_flux",
            provider_kind: "free_surface_flux",
            boundary_source: "free_surface_flux_radiator",
            host_authority_state: "modeled",
            fidelity_method: "analytic_orbital_flux",
            fidelity_rung: "rung 1",
            regime: "hot",
            situation: "Powered hot operational case.",
            tier_applied: "science_quality",
            sample_min_c: 35,
            sample_max_c: 47,
            final_mean_c: 42,
            heater_duty_fraction: 0,
            time_to_limit_h: 0.1,
            binds: "hot",
            tier_min_c: 35,
            tier_max_c: 39,
            margin_k: -8,
            hot_margin_k: -8,
            cold_margin_k: 4,
            simulated_duration_h: 8,
            no_crossing_within_simulated: false,
          },
        ]}
        transient={{
          case_id: "H1",
          tier_applied: "science_quality",
          tier_min_c: 35,
          tier_max_c: 39,
          time_to_limit_h: 0.1,
          simulated_duration_h: 8,
          crossing_side: "hot",
          crossing_temp_c: 39,
          t_h: [0, 1, 2],
          sample_c: [37, 43, 46],
        }}
        freeSurfaceFluxSensitivity={{
          hot_case_id: "H1",
          cold_case_id: "C1",
          optics_source: "data/catalogue/thermal/host_optics.yaml::architectures.free_flyer_bus",
          nominal_radiator_area_m2: 0.08,
          note: "Larger radiator area or nadir hold lowers host mean and improves hot-side margin.",
          rows: [
            { attitude: "sun_pointing", radiator_area_m2: 0.056, host_mean_c: 62, hot_margin_k: -14, cold_margin_k: 3 },
            { attitude: "sun_pointing", radiator_area_m2: 0.08, host_mean_c: 54, hot_margin_k: -9, cold_margin_k: 1 },
            { attitude: "sun_pointing", radiator_area_m2: 0.104, host_mean_c: 49, hot_margin_k: -6, cold_margin_k: -1 },
          ],
        }}
      />,
    );

    expect(screen.getByText(/provider: free_surface_flux/i)).toBeInTheDocument();
    expect(
      screen.getByText(/free-surface flux solve includes radiator rejection/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/optics source:/i)).toBeInTheDocument();
    expect(screen.getByText(/hot ref h1 · cold ref c1/i)).toBeInTheDocument();
    expect(screen.getAllByText(/radiator 0.080 m2/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/cold margin/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByTestId("representative-geometry-figure")).toBeInTheDocument();
    expect(screen.getByText(/illumination duty/i)).toBeInTheDocument();
  });
});
