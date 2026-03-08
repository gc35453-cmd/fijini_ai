import React, { Suspense, lazy } from "react";
import { createBrowserRouter, Navigate } from "react-router-dom";
import { useAuth } from "../hooks/useAuth";
import { useSettings } from "../hooks/useSettings";

const LoginPage = lazy(() =>
  import("../features/auth/LoginPage").then((module) => ({ default: module.LoginPage })),
);
const RegisterPage = lazy(() =>
  import("../features/auth/RegisterPage").then((module) => ({ default: module.RegisterPage })),
);
const DashboardLayout = lazy(() =>
  import("../layout/DashboardLayout").then((module) => ({ default: module.DashboardLayout })),
);
const DashboardPage = lazy(() =>
  import("../features/dashboard/DashboardPage").then((module) => ({ default: module.DashboardPage })),
);
const PartidosListPage = lazy(() =>
  import("../features/partidos/PartidosListPage").then((module) => ({ default: module.PartidosListPage })),
);
const AnalisisHistorialPage = lazy(() =>
  import("../features/analisis/AnalisisHistorialPage").then((module) => ({ default: module.AnalisisHistorialPage })),
);
const ApuestasRecomendarPage = lazy(() =>
  import("../features/apuestas/ApuestasRecomendarPage").then((module) => ({ default: module.ApuestasRecomendarPage })),
);
const ApuestasHistorialPage = lazy(() =>
  import("../features/apuestas/ApuestasHistorialPage").then((module) => ({ default: module.ApuestasHistorialPage })),
);
const SettingsPage = lazy(() =>
  import("../features/settings/SettingsPage").then((module) => ({ default: module.SettingsPage })),
);
const SystemInfoPage = lazy(() =>
  import("../features/system/SystemInfoPage").then((module) => ({ default: module.SystemInfoPage })),
);
const MarketValueSignalsPage = lazy(() =>
  import("../features/market/MarketValueSignalsPage").then((module) => ({ default: module.MarketValueSignalsPage })),
);
const PapertradePage = lazy(() =>
  import("../features/papertrade/PapertradePage").then((module) => ({ default: module.PapertradePage })),
);
const PicksPage = lazy(() =>
  import("../features/picks/PicksPage").then((module) => ({ default: module.PicksPage })),
);
const PerformancePage = lazy(() =>
  import("../features/performance/PerformancePage").then((module) => ({ default: module.PerformancePage })),
);

const RouteLoader = () => (
  <div className="h-screen flex items-center justify-center text-sm text-slate-400">Cargando vista...</div>
);

const lazyElement = (Component: React.LazyExoticComponent<React.ComponentType>) => (
  <Suspense fallback={<RouteLoader />}>
    <Component />
  </Suspense>
);

const ProtectedRoute = ({ children }: { children: JSX.Element }) => {
  const { isAuthenticated, isLoading } = useAuth();
  if (isLoading && !isAuthenticated) return <div className="h-screen flex items-center justify-center">Cargando...</div>;
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  return children;
};

const HomeRedirect: React.FC = () => {
  const [settings] = useSettings();

  if (settings.homePage === "picks") {
    return <Navigate to="/picks" replace />;
  }

  if (settings.homePage === "partidos") {
    return <Navigate to="/partidos" replace />;
  }

  if (settings.homePage === "apuestas") {
    return <Navigate to="/apuestas" replace />;
  }

  return lazyElement(DashboardPage);
};

export const router = createBrowserRouter([
  {
    path: "/login",
    element: lazyElement(LoginPage),
  },
  {
    path: "/registro",
    element: lazyElement(RegisterPage),
  },
  {
    path: "/",
    element: (
      <ProtectedRoute>
        {lazyElement(DashboardLayout)}
      </ProtectedRoute>
    ),
    children: [
      { index: true, element: <HomeRedirect /> },

      // Picks & Performance
      { path: "picks", element: lazyElement(PicksPage) },
      { path: "performance", element: lazyElement(PerformancePage) },

      // Partidos
      { path: "partidos", element: lazyElement(PartidosListPage) },

      // Apuestas
      { path: "apuestas", element: lazyElement(ApuestasRecomendarPage) },
      { path: "apuestas/historial", element: lazyElement(ApuestasHistorialPage) },

      // Herramientas
      { path: "analisis", element: lazyElement(AnalisisHistorialPage) },
      { path: "market/value-signals", element: lazyElement(MarketValueSignalsPage) },
      { path: "papertrade", element: lazyElement(PapertradePage) },

      // Admin
      { path: "system", element: lazyElement(SystemInfoPage) },
      { path: "settings", element: lazyElement(SettingsPage) },
    ],
  },
]);
