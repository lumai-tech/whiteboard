import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { ConopsPhaseRow } from "../../api/contracts";
import { ConopsPhaseAuthority } from "./ConopsPhaseAuthority";

const phase: ConopsPhaseRow = {
  phase_id: "p_cubesat_entry",
  label: "CubeSat Entry",
  sequence_index: 4,
  phase_type: "entry",
  body_id: "reentry_cubesat",
  phase_kind: "entry",
  predecessor_ids: ["t_separation"],
  services: {
    environment: { kind: "free_flight", provider: null },
    thermal_boundary: { kind: "free_surface", provider: null },
    power: { kind: "primary_battery", provider: null },
    data: { kind: "onboard_storage", provider: "Lumai" },
  },
  roles: {
    owner: "Lumai",
    operator: "Lumai",
    manoeuvre_executor: "hosted_service_provider",
    licence_holder: "Lumai",
  },
  start_day: null,
  end_day: null,
  duration_days: null,
  duration_lower_days: null,
  duration_upper_days: null,
  timing_basis: "ordinal-only",
  owner: "Lumai",
  host_role: null,
  payload_role: null,
  entry_condition: null,
  exit_condition: null,
  linked_mode_ids: [],
  interface_focus: ["thermal", "power", "data"],
  source: "scenario.definition.phases",
  duration_basis: "ScenarioDefinition phase state",
  source_evidence_ids: [],
  power_mode_id: null,
  power_average_w: null,
  power_peak_w: null,
  power_demand_w: null,
  power_available_w: null,
  power_margin_w: null,
  data_generated_mb: null,
  downlink_capacity_mb: null,
  data_margin_mb: null,
  recurring_activity: false,
};

describe("ConopsPhaseAuthority", () => {
  it("renders exact descriptor identity, roles, and service providers", () => {
    render(
      <ConopsPhaseAuthority
        phase={phase}
        evidenceAuthority="scenario_definition"
        legacyAdapterId={null}
      />,
    );

    expect(screen.getByText(/Scenario definition/)).toHaveTextContent(
      "scenario.definition.phases",
    );
    expect(screen.getByText("p_cubesat_entry")).toBeInTheDocument();
    expect(screen.getByText("reentry_cubesat")).toBeInTheDocument();
    expect(screen.getByText("t_separation")).toBeInTheDocument();
    expect(screen.getByText("hosted service provider")).toBeInTheDocument();
    expect(screen.getByText("primary battery")).toBeInTheDocument();
    expect(screen.getByText("onboard storage")).toBeInTheDocument();
    expect(screen.getAllByText("Lumai").length).toBeGreaterThanOrEqual(4);
  });

  it("labels legacy authority without fabricating typed services", () => {
    render(
      <ConopsPhaseAuthority
        phase={{ ...phase, services: null, roles: null, source: "mission.mission_phases" }}
        evidenceAuthority="legacy_adapter"
        legacyAdapterId="mission_phases_v1"
      />,
    );

    expect(screen.getByText(/Legacy adapter · mission_phases_v1/)).toBeInTheDocument();
    expect(screen.getByText(/this projection provides no typed phase-service contract/)).toBeInTheDocument();
  });
});
