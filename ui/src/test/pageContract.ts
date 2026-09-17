import { screen } from "@testing-library/react";

export function expectWorkflowPageContractZones(): void {
  expect(screen.getByTestId("zone-decision-header")).toBeInTheDocument();
  expect(screen.getByTestId("zone-driver-strip")).toBeInTheDocument();
  expect(screen.getByTestId("zone-primary-evidence")).toBeInTheDocument();
  expect(screen.getByTestId("zone-supporting-evidence")).toBeInTheDocument();
  expect(screen.getByTestId("zone-actions-open-items")).toBeInTheDocument();
}
