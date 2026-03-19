import React from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  Activity,
  BarChart3,
  Crosshair,
  Shield,
  Settings,
  TrendingUp,
} from "lucide-react";

type MobileItem = {
  path: string;
  label: string;
  icon: React.ReactNode;
  end?: boolean;
};

const appNav: MobileItem[] = [
  { path: "/app/dashboard", label: "Centro", icon: <Activity size={18} /> },
  { path: "/app/picks", label: "Picks", icon: <Crosshair size={18} /> },
  { path: "/app/rendimiento", label: "Rend.", icon: <TrendingUp size={18} /> },
  { path: "/app/cuenta", label: "Cuenta", icon: <Settings size={18} /> },
];

const adminNav: MobileItem[] = [
  { path: "/admin", label: "Inicio", icon: <Shield size={18} />, end: true },
  { path: "/admin/partidos", label: "Part.", icon: <Crosshair size={18} /> },
  { path: "/admin/papertrade", label: "Oper.", icon: <Activity size={18} /> },
  { path: "/admin/radar", label: "Radar", icon: <BarChart3 size={18} /> },
  { path: "/admin/analisis", label: "Anál.", icon: <TrendingUp size={18} /> },
  { path: "/admin/system", label: "Sistema", icon: <Settings size={18} /> },
];

export const MobileNav: React.FC = () => {
  const { pathname } = useLocation();
  const isAdminArea = pathname.startsWith("/admin");
  const items = isAdminArea ? adminNav : appNav;

  return (
    <nav className="fixed bottom-0 left-0 right-0 z-30 border-t border-border/70 bg-background/94 px-3 pb-[calc(env(safe-area-inset-bottom,0px)+0.75rem)] pt-3 backdrop-blur-xl lg:hidden">
      <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))` }}>
        {items.map((item) => (
          <NavLink key={item.path} to={item.path} end={item.end}>
            {({ isActive }) => (
              <div
                className={`flex flex-col items-center gap-1 rounded-2xl border px-1.5 py-3 text-[10px] font-medium transition ${
                  isActive
                    ? "border-primary/20 bg-primary/12 text-primary"
                    : "border-transparent text-muted-foreground hover:bg-card hover:text-foreground"
                }`}
              >
                {item.icon}
                <span>{item.label}</span>
              </div>
            )}
          </NavLink>
        ))}
      </div>
    </nav>
  );
};
