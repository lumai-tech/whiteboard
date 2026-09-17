import { Suspense, lazy } from "react";
import { Navigate, createBrowserRouter } from "react-router-dom";

import { AppShell } from "./shell/AppShell";
import { RouteErrorState, RouteLoadingState } from "./shell/RouteStates";

const DecisionPage = lazy(() => import("./views/DecisionPage"));
const MissionPage = lazy(() => import("./views/MissionPage"));
const EntryDescentPage = lazy(() => import("./views/mission/entry-descent/EntryDescentPage"));
const PayloadPage = lazy(() => import("./views/PayloadPage"));
const PayloadScienceReturnPage = lazy(() => import("./views/PayloadScienceReturnPage"));
const SystemPage = lazy(() => import("./views/SystemPage"));
const SafetyPage = lazy(() => import("./views/SafetyPage"));
const ProgrammePage = lazy(() => import("./views/ProgrammePage"));

function lazyPage(title: string, node: JSX.Element): JSX.Element {
  return (
    <Suspense fallback={<RouteLoadingState title={title} />}>
      {node}
    </Suspense>
  );
}

export const router = createBrowserRouter([
  {
    path: "/",
    element: <AppShell />,
    errorElement: <RouteErrorState title="Workspace" message="Route failed to load." />,
    children: [
      { index: true, element: <Navigate to="/decision/architecture" replace /> },
      { path: "decision", element: <Navigate to="/decision/architecture" replace /> },
      { path: "mission", element: <Navigate to="/mission/mission-closure" replace /> },
      { path: "payload", element: <Navigate to="/payload/survival-envelope" replace /> },
      { path: "system", element: <Navigate to="/system/physical-closure" replace /> },
      { path: "safety", element: <Navigate to="/safety/reentry-safety" replace /> },
      { path: "programme", element: <Navigate to="/programme/actions-schedule" replace /> },
      {
        path: "decision/architecture",
        element: lazyPage(
          "Architecture Decision",
          <DecisionPage view="architecture" />,
        ),
        errorElement: (
          <RouteErrorState
            title="Architecture Decision"
            message="Decision architecture route failed to load."
          />
        ),
      },
      {
        path: "decision/gate-readiness",
        element: lazyPage(
          "Gate Readiness",
          <DecisionPage view="gate-readiness" />,
        ),
        errorElement: (
          <RouteErrorState
            title="Gate Readiness"
            message="Decision gate-readiness route failed to load."
          />
        ),
      },
      {
        path: "mission/mission-closure",
        element: lazyPage(
          "Mission Closure",
          <MissionPage view="mission-closure" />,
        ),
        errorElement: (
          <RouteErrorState title="Mission Closure" message="Mission closure route failed to load." />
        ),
      },
      {
        path: "mission/entry-descent",
        element: lazyPage(
          "Entry & Descent",
          <EntryDescentPage />,
        ),
        errorElement: (
          <RouteErrorState title="Entry & Descent" message="Mission entry route failed to load." />
        ),
      },
      {
        path: "mission/visibility",
        element: lazyPage(
          "Visibility",
          <MissionPage view="visibility" />,
        ),
        errorElement: (
          <RouteErrorState title="Visibility" message="Mission visibility route failed to load." />
        ),
      },
      {
        path: "payload/survival-envelope",
        element: lazyPage(
          "Payload Survival Envelope",
          <PayloadPage view="survival-envelope" />,
        ),
        errorElement: (
          <RouteErrorState
            title="Payload Survival Envelope"
            message="Payload survival-envelope route failed to load."
          />
        ),
      },
      {
        path: "payload/science-return",
        element: lazyPage(
          "Payload Science Return",
          <PayloadScienceReturnPage />,
        ),
        errorElement: (
          <RouteErrorState
            title="Payload Science Return"
            message="Payload science-return route failed to load."
          />
        ),
      },
      {
        path: "system/physical-closure",
        element: lazyPage(
          "Physical Closure",
          <SystemPage view="physical-closure" />,
        ),
        errorElement: (
          <RouteErrorState title="Physical Closure" message="System physical route failed to load." />
        ),
      },
      {
        path: "system/functional-logical",
        element: lazyPage(
          "Functional / Logical",
          <SystemPage view="functional-logical" />,
        ),
        errorElement: (
          <RouteErrorState title="Functional / Logical" message="System functional route failed to load." />
        ),
      },
      {
        path: "safety/reentry-safety",
        element: lazyPage(
          "Re-entry Safety",
          <SafetyPage view="reentry-safety" />,
        ),
        errorElement: (
          <RouteErrorState title="Re-entry Safety" message="Safety re-entry route failed to load." />
        ),
      },
      {
        path: "safety/orbital-spectrum",
        element: lazyPage(
          "Orbital / Spectrum",
          <SafetyPage view="orbital-spectrum" />,
        ),
        errorElement: (
          <RouteErrorState title="Orbital / Spectrum" message="Safety orbital/spectrum route failed to load." />
        ),
      },
      {
        path: "programme/actions-schedule",
        element: lazyPage(
          "Actions & Schedule",
          <ProgrammePage view="actions-schedule" />,
        ),
        errorElement: (
          <RouteErrorState title="Actions & Schedule" message="Programme route failed to load." />
        ),
      },
    ],
  },
]);
