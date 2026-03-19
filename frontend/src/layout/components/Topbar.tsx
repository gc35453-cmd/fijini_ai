import React from "react";
import { useLocation } from "react-router-dom";

const routeMeta: Array<{
  prefix: string;
  title: string;
  subtitle: string;
}> = [
  { prefix: "/admin/system", title: "Sistema", subtitle: "Salud básica, tablas y trazas del entorno operativo." },
  { prefix: "/admin/analisis", title: "Análisis", subtitle: "Historial técnico y lectura detallada del comportamiento del modelo." },
  { prefix: "/admin/radar", title: "Radar", subtitle: "Señales de mercado y filtros de valor para operación interna." },
  { prefix: "/admin/papertrade", title: "Operaciones", subtitle: "Papertrade, pipeline y control diario en una sola vista." },
  { prefix: "/admin/partidos", title: "Partidos", subtitle: "Calendario operativo, estados y acceso al detalle." },
  { prefix: "/admin", title: "Consola admin", subtitle: "Operación y verificación fuera del flujo del producto." },
  { prefix: "/app/cuenta", title: "Cuenta", subtitle: "Preferencias personales y lectura del producto." },
  { prefix: "/app/rendimiento", title: "Rendimiento", subtitle: "Rendimiento visible, con menos relato y más evidencia." },
  { prefix: "/app/picks", title: "Picks", subtitle: "Selección prioritaria del día, sin ruido operativo alrededor." },
  { prefix: "/app/dashboard", title: "Centro de control", subtitle: "Estado diario, métricas clave y accesos rápidos." },
];

function resolveMeta(pathname: string) {
  const match = routeMeta
    .filter((item) => pathname === item.prefix || pathname.startsWith(`${item.prefix}/`))
    .sort((a, b) => b.prefix.length - a.prefix.length)[0];

  return match ?? { title: "Avenor.ai", subtitle: "Picks diarios y rendimiento visible." };
}

export const Topbar: React.FC = () => {
  const { pathname } = useLocation();
  const meta = resolveMeta(pathname);

  return (
    <header className="sticky top-0 z-20 border-b border-border/70 bg-background/84 backdrop-blur-xl">
      <div className="flex items-end justify-between gap-6 px-6 py-4 lg:px-8">
        <div className="min-w-0">
          <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-primary">
            Avenor.ai
          </div>
          <h2 className="truncate text-2xl font-semibold tracking-[-0.03em] text-foreground">
            {meta.title}
          </h2>
          <p className="mt-1 hidden truncate text-sm text-muted-foreground md:block">
            {meta.subtitle}
          </p>
        </div>
        <div className="hidden rounded-full border border-white/8 bg-white/[0.03] px-3 py-1.5 text-[10px] uppercase tracking-[0.2em] text-white/40 xl:inline-flex">
          by Acrenor Quant
        </div>
      </div>
    </header>
  );
};
