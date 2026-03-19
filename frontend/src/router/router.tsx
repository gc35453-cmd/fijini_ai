import React, { Suspense, lazy } from "react";
import { createBrowserRouter, Navigate } from "react-router-dom";
import { useAuth } from "../hooks/useAuth";
import { useAdminStatus } from "../hooks/useAdminStatus";

const LoginPage = lazy(() =>
  import("../features/auth/LoginPage").then((module) => ({ default: module.LoginPage })),
);
const RegisterPage = lazy(() =>
  import("../features/auth/RegisterPage").then((module) => ({ default: module.RegisterPage })),
);
const DashboardLayout = lazy(() =>
  import("../layout/DashboardLayout").then((module) => ({ default: module.DashboardLayout })),
);

// --- Product pages ---
const CommandCenterPage = lazy(() =>
  import("../features/command/CommandCenterPage").then((module) => ({ default: module.CommandCenterPage })),
);
const PicksPage = lazy(() =>
  import("../features/picks/PicksPage").then((module) => ({ default: module.PicksPage })),
);
const PerformancePage = lazy(() =>
  import("../features/performance/PerformancePage").then((module) => ({ default: module.PerformancePage })),
);
const AccountPage = lazy(() =>
  import("../features/account/AccountPage").then((module) => ({ default: module.AccountPage })),
);

// --- Admin pages ---
const AdminHomePage = lazy(() =>
  import("../features/admin/AdminHomePage").then((module) => ({ default: module.AdminHomePage })),
);
const PartidosListPage = lazy(() =>
  import("../features/partidos/PartidosListPage").then((module) => ({ default: module.PartidosListPage })),
);
const PapertradePage = lazy(() =>
  import("../features/papertrade/PapertradePage").then((module) => ({ default: module.PapertradePage })),
);
const MarketValueSignalsPage = lazy(() =>
  import("../features/market/MarketValueSignalsPage").then((module) => ({ default: module.MarketValueSignalsPage })),
);
const SystemInfoPage = lazy(() =>
  import("../features/system/SystemInfoPage").then((module) => ({ default: module.SystemInfoPage })),
);
const AnalisisHistorialPage = lazy(() =>
  import("../features/analisis/AnalisisHistorialPage").then((module) => ({ default: module.AnalisisHistorialPage })),
);

const RouteLoader = () => (
  <div className="flex min-h-screen items-center justify-center bg-background px-6 text-center">
    <div className="space-y-3">
      <div className="mx-auto h-10 w-10 animate-spin rounded-full border-2 border-primary/30 border-t-primary" />
      <p className="text-sm text-muted-foreground">Cargando Avenor.ai…</p>
    </div>
  </div>
);

const lazyElement = (Component: React.LazyExoticComponent<React.ComponentType>) => (
  <Suspense fallback={<RouteLoader />}>
    <Component />
  </Suspense>
);

const ProtectedRoute = ({ children }: { children: JSX.Element }) => {
  const { isAuthenticated, isLoading } = useAuth();

  if (isLoading && !isAuthenticated) return <RouteLoader />;
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  return children;
};

const PublicOnlyRoute = ({ children }: { children: JSX.Element }) => {
  const { isAuthenticated, isLoading } = useAuth();

  if (isLoading) return <RouteLoader />;
  if (isAuthenticated) return <Navigate to="/app/dashboard" replace />;
  return children;
};

const AdminRoute = ({ children }: { children: JSX.Element }) => {
  const { isAuthenticated, isLoading } = useAuth();
  const { isAdmin, isChecking } = useAdminStatus();

  if (isLoading || (isAuthenticated && isChecking)) return <RouteLoader />;
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  if (!isAdmin) return <Navigate to="/app/dashboard" replace />;
  return children;
};

const RoleRedirect = ({
  userTo,
  adminTo,
}: {
  userTo: string;
  adminTo?: string;
}) => {
  const { isAuthenticated, isLoading } = useAuth();
  const { isAdmin, isChecking } = useAdminStatus();

  if (isLoading || (isAuthenticated && isChecking)) return <RouteLoader />;
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  if (adminTo && isAdmin) return <Navigate to={adminTo} replace />;
  return <Navigate to={userTo} replace />;
};

export const router = createBrowserRouter([
  {
    path: "/",
    element: <Navigate to="/login" replace />,
  },
  {
    path: "/login",
    element: (
      <PublicOnlyRoute>
        {lazyElement(LoginPage)}
      </PublicOnlyRoute>
    ),
  },
  {
    path: "/registro",
    element: (
      <PublicOnlyRoute>
        {lazyElement(RegisterPage)}
      </PublicOnlyRoute>
    ),
  },
  {
    path: "/app",
    element: (
      <ProtectedRoute>
        {lazyElement(DashboardLayout)}
      </ProtectedRoute>
    ),
    children: [
      { index: true, element: <Navigate to="/app/dashboard" replace /> },
      { path: "dashboard", element: lazyElement(CommandCenterPage) },
      { path: "picks", element: lazyElement(PicksPage) },
      { path: "rendimiento", element: lazyElement(PerformancePage) },
      { path: "cuenta", element: lazyElement(AccountPage) },
      // Legacy redirect
      { path: "historial", element: <Navigate to="/app/rendimiento" replace /> },
    ],
  },
  {
    path: "/admin",
    element: (
      <AdminRoute>
        {lazyElement(DashboardLayout)}
      </AdminRoute>
    ),
    children: [
      { index: true, element: lazyElement(AdminHomePage) },
      { path: "partidos", element: lazyElement(PartidosListPage) },
      { path: "papertrade", element: lazyElement(PapertradePage) },
      { path: "pipeline", element: <Navigate to="/admin/papertrade" replace /> },
      { path: "radar", element: lazyElement(MarketValueSignalsPage) },
      { path: "analisis", element: lazyElement(AnalisisHistorialPage) },
      { path: "system", element: lazyElement(SystemInfoPage) },
    ],
  },
  // Legacy redirects
  {
    path: "/dashboard",
    element: <RoleRedirect userTo="/app/dashboard" />,
  },
  {
    path: "/picks",
    element: <RoleRedirect userTo="/app/picks" />,
  },
  {
    path: "/performance",
    element: <RoleRedirect userTo="/app/rendimiento" />,
  },
  {
    path: "/apuestas",
    element: <RoleRedirect userTo="/app/picks" />,
  },
  {
    path: "/apuestas/historial",
    element: <RoleRedirect userTo="/app/rendimiento" />,
  },
  {
    path: "/settings",
    element: <RoleRedirect userTo="/app/cuenta" />,
  },
  {
    path: "/partidos",
    element: <RoleRedirect userTo="/app/picks" adminTo="/admin/partidos" />,
  },
  {
    path: "/market/value-signals",
    element: <RoleRedirect userTo="/app/picks" adminTo="/admin/radar" />,
  },
  {
    path: "/papertrade",
    element: <RoleRedirect userTo="/app/picks" adminTo="/admin/papertrade" />,
  },
  {
    path: "/analisis",
    element: <RoleRedirect userTo="/app/picks" adminTo="/admin/analisis" />,
  },
  {
    path: "/system",
    element: <RoleRedirect userTo="/app/picks" adminTo="/admin/system" />,
  },
  {
    path: "*",
    element: <Navigate to="/" replace />,
  },
]);
