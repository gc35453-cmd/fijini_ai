import React, { useCallback, useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  Activity,
  ChevronLeft,
  ChevronRight,
  Crosshair,
  LogOut,
  BarChart3,
  Server,
  Shield,
  Sparkles,
  Settings,
  Trophy,
  TrendingUp,
} from "lucide-react";
import { readStorageWithLegacy, writeStorageAndClearLegacy } from "../../lib/storage";
import {
  LEGACY_SIDEBAR_COLLAPSED_KEYS,
  SIDEBAR_COLLAPSED_KEY,
} from "../../lib/storageKeys";
import { useAuth } from "../../hooks/useAuth";
import { useAdminStatus } from "../../hooks/useAdminStatus";

type NavItem = {
  path: string;
  label: string;
  icon: React.ReactNode;
  end?: boolean;
  caption?: string;
};

const productNav: NavItem[] = [
  { path: "/app/dashboard", label: "Centro de control", icon: <Activity size={18} />, caption: "Estado diario y señales clave" },
  { path: "/app/picks", label: "Picks", icon: <Crosshair size={18} />, caption: "Selección prioritaria" },
  { path: "/app/rendimiento", label: "Rendimiento", icon: <TrendingUp size={18} />, caption: "ROI, CLV y calibración" },
  { path: "/app/cuenta", label: "Cuenta", icon: <Settings size={18} />, caption: "Perfil y preferencias" },
];

const adminNav: NavItem[] = [
  { path: "/admin", label: "Resumen", icon: <Shield size={18} />, end: true, caption: "Operación diaria" },
  { path: "/admin/partidos", label: "Partidos", icon: <Trophy size={18} />, caption: "Calendario y estados" },
  { path: "/admin/papertrade", label: "Operaciones", icon: <Activity size={18} />, caption: "Papertrade y pipeline" },
  { path: "/admin/radar", label: "Radar", icon: <BarChart3 size={18} />, caption: "Señales de mercado" },
  { path: "/admin/analisis", label: "Análisis", icon: <Sparkles size={18} />, caption: "Historial y diagnóstico" },
  { path: "/admin/system", label: "Sistema", icon: <Server size={18} />, caption: "Salud y tablas" },
];

// ---------------------------------------------------------------------------
// Text container with two-phase animation:
//   Collapsing → opacity fades fast (150ms), then width shrinks (300ms)
//   Expanding  → width grows first (300ms), then opacity fades in (200ms, 150ms delay)
// ---------------------------------------------------------------------------
const SidebarText: React.FC<{
  collapsed: boolean;
  className?: string;
  children: React.ReactNode;
}> = ({ collapsed, className = "", children }) => (
  <div
    className={`overflow-hidden whitespace-nowrap ${
      collapsed ? "max-w-0 opacity-0 pl-0" : "max-w-[200px] opacity-100 pl-3"
    } ${className}`}
    style={{
      transition: collapsed
        ? "max-width 0ms, padding 0ms, opacity 150ms ease"
        : "max-width 300ms ease, padding 300ms ease, opacity 200ms ease 150ms",
    }}
  >
    {children}
  </div>
);

// ---------------------------------------------------------------------------
const SidebarItem = ({ item, collapsed }: { item: NavItem; collapsed: boolean }) => (
  <NavLink to={item.path} end={item.end}>
    {({ isActive }) => (
      <div
        className={`group relative rounded-2xl border py-2.5 transition-colors duration-200 ${
          isActive
            ? "border-primary/20 bg-primary/10 text-white shadow-[0_12px_28px_rgba(10,18,28,0.16)]"
            : "border-transparent text-white/60 hover:border-white/8 hover:bg-white/[0.04] hover:text-white"
        } ${collapsed ? "flex justify-center px-0" : "px-3"}`}
        title={collapsed ? item.label : undefined}
      >
        <div className="flex items-center">
          <span
            className={`flex size-9 shrink-0 items-center justify-center rounded-xl transition ${
              isActive ? "bg-primary/18 text-primary" : "bg-white/6 text-white/60 group-hover:bg-white/10"
            }`}
          >
            {item.icon}
          </span>
          <SidebarText collapsed={collapsed}>
            <div className="truncate text-sm font-medium">{item.label}</div>
            {item.caption && (
              <div className="truncate text-[11px] text-white/36">{item.caption}</div>
            )}
          </SidebarText>
        </div>
      </div>
    )}
  </NavLink>
);

// ---------------------------------------------------------------------------
export const Sidebar: React.FC = () => {
  const { pathname } = useLocation();
  const { user, logout } = useAuth();
  const { isAdmin } = useAdminStatus();

  const [collapsed, setCollapsed] = useState(() => {
    try {
      const stored = readStorageWithLegacy(
        localStorage,
        SIDEBAR_COLLAPSED_KEY,
        LEGACY_SIDEBAR_COLLAPSED_KEYS,
      );
      return stored === "true";
    } catch {
      return false;
    }
  });

  const toggle = useCallback(() => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        writeStorageAndClearLegacy(
          localStorage,
          SIDEBAR_COLLAPSED_KEY,
          String(next),
          LEGACY_SIDEBAR_COLLAPSED_KEYS,
        );
      } catch {
        /* noop */
      }
      return next;
    });
  }, []);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "b") {
        e.preventDefault();
        toggle();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [toggle]);

  const isAdminArea = pathname.startsWith("/admin");
  const navItems = isAdminArea ? adminNav : productNav;
  const initial = (user?.email?.[0] ?? "?").toUpperCase();

  return (
    <aside
      className={`hidden h-screen shrink-0 border-r border-white/5 bg-[linear-gradient(180deg,_#081320_0%,_#0d1b2f_100%)] text-white lg:flex ${
        collapsed ? "w-[76px]" : "w-[300px]"
      }`}
    >
      <div className={`relative flex h-full w-full flex-col overflow-y-auto overflow-x-hidden pb-4 pt-5 ${collapsed ? "px-2" : "px-3"}`}>
        {/* Toggle button */}
        <button
          type="button"
          onClick={toggle}
          className="absolute -right-0 top-7 z-10 flex size-6 items-center justify-center rounded-full border border-white/10 bg-[#0e1f35] text-white/50 transition hover:bg-white/10 hover:text-white"
          title={collapsed ? "Expandir (Ctrl+B)" : "Colapsar (Ctrl+B)"}
        >
          {collapsed ? <ChevronRight size={14} /> : <ChevronLeft size={14} />}
        </button>

        {/* Brand */}
        <div className={`panel-strong rounded-[24px] ${collapsed ? "flex justify-center p-3" : "p-4"}`}>
          <div className="flex items-center">
            <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary/15 text-primary ring-1 ring-primary/20">
              <Sparkles size={18} />
            </div>
            <SidebarText collapsed={collapsed}>
              <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-primary/80">
                Avenor.ai
              </div>
              <div className="mt-0.5 text-base font-semibold tracking-[-0.02em]">
                {isAdminArea ? "Consola admin" : "Picks del día"}
              </div>
              <div className="text-[10px] uppercase tracking-[0.18em] text-white/35">
                by Acrenor Quant
              </div>
            </SidebarText>
          </div>
          {/* Description — vertical collapse */}
          <div className={`overflow-hidden transition-all duration-300 ${
            collapsed ? "mt-0 max-h-0 opacity-0" : "mt-4 max-h-[80px] opacity-100"
          }`}>
            <p className="text-xs leading-6 text-white/40">
              {isAdminArea
                ? "Operación, verificación y lectura interna fuera del flujo del suscriptor."
                : "Señales claras, rendimiento visible y contexto suficiente para decidir."}
            </p>
          </div>
        </div>

        {/* Navigation */}
        <div className="mt-3">
          <nav className="space-y-3">
            {navItems.map((item) => (
              <SidebarItem key={item.path} item={item} collapsed={collapsed} />
            ))}
          </nav>
        </div>

        {/* Bottom section */}
        <div className="mt-4 space-y-3">
          {isAdmin && (
            <NavLink to={isAdminArea ? "/app/picks" : "/admin"}>
              <div
                className={`panel-base rounded-2xl py-2.5 text-white/75 transition-colors hover:bg-white/8 hover:text-white ${collapsed ? "flex justify-center px-0" : "px-3"}`}
                title={collapsed ? (isAdminArea ? "Volver al producto" : "Admin") : undefined}
              >
                <div className="flex items-center">
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-white/6">
                    <Shield size={18} />
                  </span>
                  <SidebarText collapsed={collapsed}>
                    <div className="text-sm font-medium">
                      {isAdminArea ? "Volver al producto" : "Abrir admin"}
                    </div>
                    <div className="text-[11px] text-white/36">
                      {isAdminArea ? "Picks y rendimiento" : "Operación y control"}
                    </div>
                  </SidebarText>
                </div>
              </div>
            </NavLink>
          )}

          {/* User */}
          <div className={`panel-base rounded-2xl ${collapsed ? "flex flex-col items-center p-2" : "p-3"}`}>
            <div className="flex items-center">
              <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary/15 text-sm font-semibold text-primary">
                {initial}
              </div>
              <SidebarText collapsed={collapsed} className="flex-1">
                <div className="truncate text-sm font-medium text-white">{user?.email ?? "Sin sesión"}</div>
                <div className="text-[10px] uppercase tracking-[0.2em] text-white/30">
                  {isAdminArea ? "Sesión admin" : "Sesión suscriptor"}
                </div>
              </SidebarText>
            </div>

            <button
              type="button"
              onClick={logout}
              className={`flex items-center rounded-xl border border-white/8 bg-white/[0.03] text-sm text-white/55 transition hover:bg-white/8 hover:text-white ${
                collapsed ? "mt-2 size-10 justify-center" : "mt-3 w-full justify-between px-3 py-2.5"
              }`}
              title={collapsed ? "Cerrar sesión" : undefined}
            >
              {!collapsed && <span>Salir</span>}
              <LogOut size={15} />
            </button>
          </div>
        </div>
      </div>
    </aside>
  );
};
