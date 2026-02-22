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
const PartidoDetallePage = lazy(() =>
  import("../features/partidos/PartidoDetallePage").then((module) => ({ default: module.PartidoDetallePage })),
);
const AnalisisHistorialPage = lazy(() =>
  import("../features/analisis/AnalisisHistorialPage").then((module) => ({ default: module.AnalisisHistorialPage })),
);
const AnalisisDetallePage = lazy(() =>
  import("../features/analisis/AnalisisDetallePage").then((module) => ({ default: module.AnalisisDetallePage })),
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
const MePage = lazy(() =>
  import("../features/me/MePage").then((module) => ({ default: module.MePage })),
);
const DebugPage = lazy(() =>
  import("../features/debug/DebugPage").then((module) => ({ default: module.DebugPage })),
);
const MarketValueSignalsPage = lazy(() =>
  import("../features/market/MarketValueSignalsPage").then((module) => ({ default: module.MarketValueSignalsPage })),
);
const PapertradePage = lazy(() =>
  import("../features/papertrade/PapertradePage").then((module) => ({ default: module.PapertradePage })),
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

  if (settings.homePage === "partidos") {
    return <Navigate to="/partidos" replace />;
  }

  if (settings.homePage === "apuestas") {
    return <Navigate to="/apuestas" replace />;
  }

  return lazyElement(DashboardPage);
};

const AdvancedToolsRoute = ({ children }: { children: JSX.Element }) => {
  const [settings] = useSettings();
  if (!settings.showAdvancedTools) {
    return <Navigate to="/settings?tab=general" replace />;
  }
  return children;
};

export const router = createBrowserRouter([
  {
    path: "/login",
    element: lazyElement(LoginPage),
  },
  {
    path: "/me",
    element: (
      <ProtectedRoute>
        {lazyElement(MePage)}
      </ProtectedRoute>
    ),
  },
  {
    path: "/debug",
    element: (
      <ProtectedRoute>
        {lazyElement(DebugPage)}
      </ProtectedRoute>
    ),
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
      
      // Partidos
      { path: "partidos", element: lazyElement(PartidosListPage) },
      { path: "partidos/:id", element: lazyElement(PartidoDetallePage) },
      
      // Análisis
      {
        path: "analisis",
        element: (
          <AdvancedToolsRoute>
            {lazyElement(AnalisisHistorialPage)}
          </AdvancedToolsRoute>
        ),
      },
      {
        path: "analisis/:id",
        element: (
          <AdvancedToolsRoute>
            {lazyElement(AnalisisDetallePage)}
          </AdvancedToolsRoute>
        ),
      },
      
      // Apuestas
      { path: "apuestas", element: lazyElement(ApuestasRecomendarPage) },
      { path: "apuestas/historial", element: lazyElement(ApuestasHistorialPage) },
      {
        path: "market/value-signals",
        element: (
          <AdvancedToolsRoute>
            {lazyElement(MarketValueSignalsPage)}
          </AdvancedToolsRoute>
        ),
      },
      {
        path: "papertrade",
        element: (
          <AdvancedToolsRoute>
            {lazyElement(PapertradePage)}
          </AdvancedToolsRoute>
        ),
      },
      
      // Admin
      { path: "ml", element: <Navigate to="/settings?tab=ml" replace /> },
      { path: "system", element: lazyElement(SystemInfoPage) },
      { path: "settings", element: lazyElement(SettingsPage) },
    ],
  },
]);
