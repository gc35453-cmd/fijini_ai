import React from "react";
import { createBrowserRouter, Navigate } from "react-router-dom";
import { LoginPage } from "../features/auth/LoginPage";
import { RegisterPage } from "../features/auth/RegisterPage";
import { DashboardLayout } from "../layout/DashboardLayout";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { PartidosListPage } from "../features/partidos/PartidosListPage";
import { PartidoDetallePage } from "../features/partidos/PartidoDetallePage";
import { AnalisisHistorialPage } from "../features/analisis/AnalisisHistorialPage";
import { AnalisisDetallePage } from "../features/analisis/AnalisisDetallePage";
import { ApuestasRecomendarPage } from "../features/apuestas/ApuestasRecomendarPage";
import { ApuestasHistorialPage } from "../features/apuestas/ApuestasHistorialPage";
import { SettingsPage } from "../features/settings/SettingsPage";
import { SystemInfoPage } from "../features/system/SystemInfoPage";
import { useAuth } from "../hooks/useAuth";
import { MePage } from "../features/me/MePage";
import { DebugPage } from "../features/debug/DebugPage";
import { useSettings } from "../hooks/useSettings";
import { MarketValueSignalsPage } from "../features/market/MarketValueSignalsPage";
import { PapertradePage } from "../features/papertrade/PapertradePage";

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

  return <DashboardPage />;
};

export const router = createBrowserRouter([
  {
    path: "/login",
    element: <LoginPage />,
  },
  {
    path: "/me",
    element: (
      <ProtectedRoute>
        <MePage />
      </ProtectedRoute>
    ),
  },
  {
    path: "/debug",
    element: (
      <ProtectedRoute>
        <DebugPage />
      </ProtectedRoute>
    ),
  },
  {
    path: "/registro",
    element: <RegisterPage />,
  },
  {
    path: "/",
    element: (
      <ProtectedRoute>
        <DashboardLayout />
      </ProtectedRoute>
    ),
    children: [
      { index: true, element: <HomeRedirect /> },
      
      // Partidos
      { path: "partidos", element: <PartidosListPage /> },
      { path: "partidos/:id", element: <PartidoDetallePage /> },
      
      // Análisis
      { path: "analisis", element: <AnalisisHistorialPage /> },
      { path: "analisis/:id", element: <AnalisisDetallePage /> },
      
      // Apuestas
      { path: "apuestas", element: <ApuestasRecomendarPage /> }, // Default a recomendar
      { path: "apuestas/historial", element: <ApuestasHistorialPage /> },
      { path: "market/value-signals", element: <MarketValueSignalsPage /> },
      { path: "papertrade", element: <PapertradePage /> },
      
      // Admin
      { path: "ml", element: <Navigate to="/settings?tab=ml" replace /> },
      { path: "system", element: <SystemInfoPage /> },
      { path: "settings", element: <SettingsPage /> },
    ],
  },
]);
