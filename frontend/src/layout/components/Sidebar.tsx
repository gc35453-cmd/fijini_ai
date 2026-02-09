import React from "react";
import { NavLink } from "react-router-dom";
import {
  Zap,
  LayoutDashboard,
  Trophy,
  LineChart,
  History,
  Settings,
  BarChart3,
  BadgeDollarSign,
} from "lucide-react";
import { useAuth } from "../../hooks/useAuth";

type NavItem = {
  path: string;
  label: string;
  icon: React.ReactNode;
};

const NAV: NavItem[] = [
  { path: "/", label: "Dashboard", icon: <LayoutDashboard size={20} /> },
  { path: "/partidos", label: "Matches", icon: <Trophy size={20} /> },
  { path: "/apuestas", label: "Opportunities", icon: <LineChart size={20} /> },
  { path: "/market/value-signals", label: "Value Signals", icon: <BarChart3 size={20} /> },
  { path: "/papertrade", label: "Papertrade", icon: <BadgeDollarSign size={20} /> },
  { path: "/analisis", label: "Analysis History", icon: <History size={20} /> },
  { path: "/settings", label: "Settings", icon: <Settings size={20} /> },
];

export const Sidebar: React.FC = () => {
  const { user } = useAuth();

  const initial = (user?.email?.[0] ?? "?").toUpperCase();

  return (
    <aside className="w-20 lg:w-64 flex-shrink-0 bg-background-dark border-r border-[#1e2538] flex flex-col justify-between transition-all duration-300 z-20 h-full">
      <div>
        {/* Branding */}
        <div className="h-16 flex items-center px-4 lg:px-6 gap-3 border-b border-[#1e2538]/50">
          <div className="size-8 rounded-full bg-gradient-to-br from-primary to-blue-600 flex items-center justify-center shrink-0">
            <Zap className="text-white w-5 h-5 fill-white" />
          </div>
          <div className="hidden lg:flex flex-col">
            <h1 className="text-white text-base font-bold leading-none tracking-tight">
              Fijini.ai
            </h1>
            <span className="text-[10px] text-primary font-medium tracking-wider uppercase mt-1">
              Pro Suite
            </span>
          </div>
        </div>

        {/* Navigation */}
        <nav className="flex flex-col gap-1 p-3 mt-2">
          {NAV.map((item) => (
            <NavLink key={item.path} to={item.path} end={item.path === "/"}>
              {({ isActive }) => (
                <div
                  className={
                    "flex items-center gap-3 px-3 py-3 rounded-lg transition-colors group relative overflow-hidden " +
                    (isActive
                      ? "bg-[#151a2d] border border-[#262e54] text-white"
                      : "text-text-muted hover:text-white hover:bg-[#151a2d]/60")
                  }
                >
                  {isActive && (
                    <div className="absolute left-0 top-0 bottom-0 w-1 bg-primary rounded-l-lg" />
                  )}
                  <span
                    className={
                      "ml-1 transition-colors " +
                      (isActive ? "text-primary" : "group-hover:text-primary")
                    }
                  >
                    {item.icon}
                  </span>
                  <span className="hidden lg:block text-sm font-medium">
                    {item.label}
                  </span>
                </div>
              )}
            </NavLink>
          ))}
        </nav>
      </div>

      {/* User Profile */}
      <div className="p-4 border-t border-[#1e2538]">
        <div className="flex items-center gap-3 cursor-pointer hover:opacity-90 transition-opacity">
          <div className="size-9 rounded-full bg-[#262e54] border border-[#1e2538] flex items-center justify-center text-white font-bold">
            {initial}
          </div>
          <div className="hidden lg:flex flex-col min-w-0">
            <span className="text-sm font-medium text-white truncate">
              {user?.email ?? "Sin sesión"}
            </span>
            <span className="text-xs text-text-muted">Personal</span>
          </div>
        </div>
      </div>
    </aside>
  );
};
