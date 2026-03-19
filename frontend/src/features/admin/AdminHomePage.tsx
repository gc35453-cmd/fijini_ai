import React from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  ArrowRight,
  BarChart3,
  LineChart,
  Server,
  Trophy,
} from "lucide-react";

const tools = [
  {
    to: "/admin/papertrade",
    title: "Operaciones",
    body: "Papertrade, corrida diaria y calibración en una sola consola.",
    icon: Activity,
  },
  {
    to: "/admin/radar",
    title: "Radar",
    body: "Exploración de señales y filtros del motor en entorno controlado.",
    icon: LineChart,
  },
  {
    to: "/admin/analisis",
    title: "Análisis",
    body: "Historial técnico y diagnóstico del comportamiento del modelo.",
    icon: BarChart3,
  },
  {
    to: "/admin/partidos",
    title: "Partidos",
    body: "Vista operativa del calendario y acceso al detalle de cada fixture.",
    icon: Trophy,
  },
  {
    to: "/admin/system",
    title: "Sistema",
    body: "Chequeos de tablas y visibilidad básica del estado interno.",
    icon: Server,
  },
];

export const AdminHomePage: React.FC = () => {
  return (
    <div className="page-enter space-y-6 px-6 py-8 lg:px-8">
      <section className="panel-strong rounded-[32px] p-8 lg:p-10">
        <div className="grid gap-6 lg:grid-cols-[1.15fr_0.85fr]">
          <div>
            <div className="eyebrow">Consola admin</div>
            <h1 className="mt-3 max-w-3xl text-4xl font-semibold tracking-[-0.04em] text-white">
              Operación, control y diagnóstico.
            </h1>
            <p className="mt-3 max-w-2xl text-sm leading-7 text-white/48">
              Esta zona comparte sistema visual con el producto, pero prioriza densidad,
              lectura operativa y separación clara respecto de la experiencia del suscriptor.
            </p>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="panel-base rounded-[22px] p-4">
              <div className="eyebrow">Alcance</div>
              <p className="mt-2 text-sm font-medium text-white/84">
                Papertrade, radar, análisis y sistema en un mismo shell.
              </p>
            </div>
            <div className="panel-base rounded-[22px] p-4">
              <div className="eyebrow">Disciplina</div>
              <p className="mt-2 text-sm font-medium text-white/84">
                Menos ornamentación, más contexto y acciones críticas visibles.
              </p>
            </div>
          </div>
        </div>
      </section>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {tools.map(({ to, title, body, icon: Icon }) => (
          <Link
            key={to}
            to={to}
            className="panel-base group rounded-[28px] p-6 transition hover:-translate-y-0.5 hover:border-primary/24"
          >
            <div className="flex items-center justify-between">
              <div className="flex size-12 items-center justify-center rounded-2xl bg-primary/10 text-primary">
                <Icon className="h-5 w-5" />
              </div>
              <ArrowRight className="h-4 w-4 text-muted-foreground transition group-hover:text-primary" />
            </div>
            <h2 className="mt-6 text-xl font-semibold tracking-[-0.02em] text-foreground">{title}</h2>
            <p className="mt-3 text-sm leading-7 text-muted-foreground">{body}</p>
          </Link>
        ))}
      </div>
    </div>
  );
};
