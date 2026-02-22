import React from "react";
import { useLocation } from "react-router-dom";
import { Bell, LogOut } from "lucide-react";
import { useAuth } from "../../hooks/useAuth";

const TITLE_MAP: Array<{ prefix: string; title: string; subtitle: string }> = [
  { prefix: "/", title: "Dashboard", subtitle: "Resumen del día, oportunidades destacadas y estado del sistema" },
  { prefix: "/partidos", title: "Partidos", subtitle: "Partidos del día y acceso rápido a oportunidades" },
  { prefix: "/apuestas/historial", title: "Mis Apuestas", subtitle: "Estado de apuestas registradas: pendiente, ganada o perdida" },
  { prefix: "/apuestas", title: "Oportunidades", subtitle: "Picks recomendados para el partido o mercado seleccionado" },
  { prefix: "/market/value-signals", title: "Radar técnico", subtitle: "Explorador avanzado de señales y filtros del motor" },
  { prefix: "/papertrade", title: "Simulación técnica", subtitle: "Pruebas avanzadas de paper trading y métricas de calibración" },
  { prefix: "/analisis", title: "Análisis IA", subtitle: "Diagnóstico avanzado de predicciones y rendimiento" },
  { prefix: "/settings", title: "Ajustes", subtitle: "Configuracion del sistema y preferencias" },
];

function resolveTitle(pathname: string) {
  // match the longest prefix first
  const candidates = TITLE_MAP
    .filter((x) => pathname === x.prefix || pathname.startsWith(x.prefix + "/"))
    .sort((a, b) => b.prefix.length - a.prefix.length);

  return candidates[0] ?? { title: "Fijini.ai", subtitle: "" };
}

export const Topbar: React.FC = () => {
  const { user, logout } = useAuth();
  const { pathname } = useLocation();
  const { title, subtitle } = resolveTitle(pathname);

  const initial = (user?.email?.[0] ?? "?").toUpperCase();

  return (
    <header className="h-16 px-6 flex items-center justify-between border-b border-border bg-background/90 backdrop-blur-md sticky top-0 z-20 shrink-0">
      <div className="flex flex-col min-w-0">
        <h2 className="text-base lg:text-lg font-bold text-foreground tracking-tight truncate">
          {title}
        </h2>
        <p className="text-xs text-muted-foreground hidden sm:block truncate">
          {subtitle}
        </p>
      </div>

      <div className="flex items-center gap-4">
        <span className="inline-flex" title="Próximamente">
          <button
            type="button"
            className="relative p-2 text-muted-foreground hover:text-foreground transition-colors disabled:opacity-60 disabled:cursor-not-allowed"
            disabled
            aria-label="Notificaciones (Próximamente)"
          >
            <Bell size={20} />
            <span className="absolute top-2 right-2 size-2 bg-accent-magenta rounded-full border border-background" />
          </button>
        </span>

        <div className="h-8 w-[1px] bg-border" />

        <div className="hidden md:flex flex-col items-end">
          <span className="text-xs text-muted-foreground uppercase tracking-wider">Usuario</span>
          <span className="text-sm font-bold text-foreground truncate max-w-[220px]">
            {user?.email ?? "Sin sesión"}
          </span>
        </div>

        <div className="h-9 w-9 bg-card rounded-full flex items-center justify-center text-foreground font-bold border border-border">
          {initial}
        </div>

        <button
          onClick={logout}
          className="flex items-center gap-2 text-xs font-semibold text-muted-foreground hover:text-foreground transition-colors"
          title="Salir"
          type="button"
        >
          <LogOut size={16} />
          <span className="hidden lg:block">Salir</span>
        </button>
      </div>
    </header>
  );
};
