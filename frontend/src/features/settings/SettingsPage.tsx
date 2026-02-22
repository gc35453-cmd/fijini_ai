import React, { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useSettings, type SettingsState, type SettingsTabId } from "../../hooks/useSettings";
import { useTheme } from "../../providers/ThemeProvider";
import apiClient from "../../lib/apiClient";

interface SettingsTabsProps {
  activeTab: SettingsTabId;
  onChange: (tab: SettingsTabId) => void;
}

const SettingsTabs: React.FC<SettingsTabsProps> = ({ activeTab, onChange }) => {
  return (
    <div className="border-b border-border">
      <div className="flex gap-8">
        {/* General */}
        <button
          type="button"
          onClick={() => onChange("general")}
          className={
            "pb-4 border-b-2 text-sm px-2 flex items-center gap-2 transition-colors " +
            (activeTab === "general"
              ? "border-primary text-primary font-bold"
              : "border-transparent text-muted-foreground hover:text-foreground hover:border-primary/40 font-medium")
          }
        >
          <span className="material-symbols-outlined text-lg">tune</span>
          General
        </button>

        {/* System */}
        <button
          type="button"
          onClick={() => onChange("system")}
          className={
            "pb-4 border-b-2 text-sm px-2 flex items-center gap-2 transition-colors " +
            (activeTab === "system"
              ? "border-primary text-primary font-bold"
              : "border-transparent text-muted-foreground hover:text-foreground hover:border-primary/40 font-medium")
          }
        >
          <span className="material-symbols-outlined text-lg">dns</span>
          System
        </button>

        {/* ML Admin */}
        <button
          type="button"
          onClick={() => onChange("ml")}
          className={
            "pb-4 border-b-2 text-sm px-2 flex items-center gap-2 transition-colors " +
            (activeTab === "ml"
              ? "border-primary text-primary font-bold"
              : "border-transparent text-muted-foreground hover:text-foreground hover:border-primary/40 font-medium")
          }
        >
          <span className="material-symbols-outlined text-lg">smart_toy</span>
          ML Admin
        </button>
      </div>
    </div>
  );
};

/* -------------------- SECCIÓN: GENERAL -------------------- */

interface SettingsGeneralSectionProps {
  settings: SettingsState;
  onUpdate: (next: Partial<SettingsState>) => void;
}

const THEME_OPTIONS = [
  { value: "light" as const, label: "Light", icon: "light_mode" },
  { value: "dark" as const, label: "Dark", icon: "dark_mode" },
  { value: "system" as const, label: "System", icon: "desktop_windows" },
];

const SettingsGeneralSection: React.FC<SettingsGeneralSectionProps> = ({
  settings,
  onUpdate,
}) => {
  const { theme, setTheme } = useTheme();

  return (
    <section className="pt-8">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Card: Apariencia y UX */}
        <div className="bg-card rounded-xl p-6 border border-border shadow-xl space-y-4">
          <div className="flex items-center justify-between gap-3">
            <div>
              <h3 className="text-lg font-bold text-foreground flex items-center gap-2">
                <span className="material-symbols-outlined text-primary">
                  palette
                </span>
                Apariencia &amp; UX
              </h3>
              <p className="text-xs text-muted-foreground mt-1">
                Ajustes visuales que afectan a toda la interfaz de Fijini.ai.
              </p>
            </div>
            <span className="px-2 py-1 rounded-full bg-secondary text-[11px] text-muted-foreground border border-border">
              Global
            </span>
          </div>

          <div className="space-y-4 pt-2">
            {/* Theme selector: Light / Dark / System */}
            <div className="space-y-2">
              <p className="text-sm font-medium text-foreground">Tema</p>
              <p className="text-xs text-muted-foreground">
                Selecciona el modo de color de la interfaz.
              </p>
              <div className="flex gap-2 pt-1">
                {THEME_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setTheme(opt.value)}
                    className={`flex-1 flex items-center justify-center gap-2 px-3 py-2.5 rounded-lg border text-sm font-medium transition-all ${
                      theme === opt.value
                        ? "bg-primary/15 border-primary text-primary"
                        : "bg-secondary border-border text-muted-foreground hover:text-foreground hover:border-primary/40"
                    }`}
                  >
                    <span className="material-symbols-outlined text-base">
                      {opt.icon}
                    </span>
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Toggle: Modo compacto */}
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-sm font-medium text-foreground">Modo compacto</p>
                <p className="text-xs text-muted-foreground">
                  Reduce padding y tamaños para ver más información en pantalla.
                </p>
              </div>
              <button
                type="button"
                onClick={() => onUpdate({ compactMode: !settings.compactMode })}
                className={`relative inline-flex h-6 w-11 items-center rounded-full border ${
                  settings.compactMode
                    ? "bg-primary/30 border-primary/60"
                    : "bg-secondary border-border"
                }`}
              >
                <span
                  className={`inline-block h-5 w-5 rounded-full transition-transform ${
                    settings.compactMode
                      ? "bg-primary translate-x-5 shadow-[0_0_8px_rgba(40,182,132,0.8)]"
                      : "bg-foreground translate-x-1"
                  }`}
                />
              </button>
            </div>

            {/* Select: Formato de cuotas */}
            <div className="space-y-1 pt-1">
              <label className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                Formato de cuotas
              </label>
              <div className="relative">
                <select
                  value={settings.oddsFormat}
                  onChange={(e) =>
                    onUpdate({
                      oddsFormat: e.target.value as SettingsState["oddsFormat"],
                    })
                  }
                  className="w-full bg-secondary border border-border text-foreground text-sm rounded-lg pr-9 pl-3 py-2 focus:outline-none focus:ring-2 focus:ring-ring focus:border-ring appearance-none"
                >
                  <option value="decimal">Decimal (1.85)</option>
                  <option value="fractional">Fraccional (17/20)</option>
                  <option value="american">Americano (-120)</option>
                </select>
                <span className="material-symbols-outlined absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground text-base pointer-events-none">
                  expand_more
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Card: Comportamiento de la app */}
        <div className="bg-card rounded-xl p-6 border border-border shadow-xl space-y-4">
          <div>
            <h3 className="text-lg font-bold text-foreground flex items-center gap-2">
              <span className="material-symbols-outlined text-primary">
                tune
              </span>
              Comportamiento de la app
            </h3>
            <p className="text-xs text-muted-foreground mt-1">
              Define cómo responde Fijini.ai cuando entras al sistema.
            </p>
          </div>

          <div className="space-y-4 pt-2">
            {/* Select: Página inicial */}
            <div className="space-y-1">
              <label className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                Página inicial
              </label>
              <div className="relative">
                <select
                  value={settings.homePage}
                  onChange={(e) =>
                    onUpdate({
                      homePage: e.target.value as SettingsState["homePage"],
                    })
                  }
                  className="w-full bg-secondary border border-border text-foreground text-sm rounded-lg pr-9 pl-3 py-2 focus:outline-none focus:ring-2 focus:ring-ring focus:border-ring appearance-none"
                >
                  <option value="dashboard">Dashboard</option>
                  <option value="partidos">Lista de Partidos</option>
                  <option value="apuestas">Apuestas recomendadas</option>
                </select>
                <span className="material-symbols-outlined absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground text-base pointer-events-none">
                  expand_more
                </span>
              </div>
            </div>

            {/* Select: Zona horaria */}
            <div className="space-y-1">
              <label className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                Zona horaria
              </label>
              <div className="relative">
                <select
                  value={settings.timezone}
                  onChange={(e) =>
                    onUpdate({
                      timezone: e.target.value as SettingsState["timezone"],
                    })
                  }
                  className="w-full bg-secondary border border-border text-foreground text-sm rounded-lg pr-9 pl-3 py-2 focus:outline-none focus:ring-2 focus:ring-ring focus:border-ring appearance-none"
                >
                  <option value="America/Argentina/San_Juan">
                    (GMT-03:00) Argentina
                  </option>
                  <option value="America/New_York">
                    (GMT-05:00) Eastern Time
                  </option>
                  <option value="UTC">(GMT+00:00) UTC</option>
                </select>
                <span className="material-symbols-outlined absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground text-base pointer-events-none">
                  expand_more
                </span>
              </div>
            </div>

            {/* Toggle: Confirmar apuestas */}
            <div className="flex items-center justify-between gap-3 pt-1">
              <div>
                <p className="text-sm font-medium text-foreground">
                  Confirmar antes de registrar apuesta
                </p>
                <p className="text-xs text-muted-foreground">
                  Muestra un modal de confirmación cuando marcas una apuesta
                  como apostada.
                </p>
              </div>
              <button
                type="button"
                onClick={() =>
                  onUpdate({
                    confirmBeforeRegisterBet: !settings.confirmBeforeRegisterBet,
                  })
                }
                className={`relative inline-flex h-6 w-11 items-center rounded-full border ${
                  settings.confirmBeforeRegisterBet
                    ? "bg-primary/30 border-primary/60"
                    : "bg-secondary border-border"
                }`}
              >
                <span
                  className={`inline-block h-5 w-5 rounded-full transition-transform ${
                    settings.confirmBeforeRegisterBet
                      ? "bg-primary translate-x-5 shadow-[0_0_8px_rgba(40,182,132,0.8)]"
                      : "bg-foreground translate-x-1"
                  }`}
                />
              </button>
            </div>

            {/* Toggle: Herramientas avanzadas */}
            <div className="flex items-center justify-between gap-3 pt-1">
              <div>
                <p className="text-sm font-medium text-foreground">
                  Mostrar herramientas avanzadas
                </p>
                <p className="text-xs text-muted-foreground">
                  Habilita Radar técnico, Simulación técnica y Análisis IA en el menú lateral.
                </p>
              </div>
              <button
                type="button"
                onClick={() =>
                  onUpdate({
                    showAdvancedTools: !settings.showAdvancedTools,
                  })
                }
                className={`relative inline-flex h-6 w-11 items-center rounded-full border ${
                  settings.showAdvancedTools
                    ? "bg-primary/30 border-primary/60"
                    : "bg-secondary border-border"
                }`}
              >
                <span
                  className={`inline-block h-5 w-5 rounded-full transition-transform ${
                    settings.showAdvancedTools
                      ? "bg-primary translate-x-5 shadow-[0_0_8px_rgba(40,182,132,0.8)]"
                      : "bg-foreground translate-x-1"
                  }`}
                />
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};

/* -------------------- SECCIÓN: SYSTEM -------------------- */

interface SettingsActionProps {
  onNotImplemented: () => void;
}

interface SystemHealthData {
  status: string;
  version?: string;
  database?: { status: string; info?: string };
  ai_engine?: { status: string; info?: string };
  timestamp?: string;
}

interface SystemInfoData {
  estadisticas?: {
    analisis_realizados?: number;
    partidos_registrados?: number;
    usuarios?: number;
  };
  ultimo_analisis?: { fecha: string; partido: string } | null;
  timestamp?: string;
}

const SettingsSystemSection: React.FC<SettingsActionProps> = ({
  onNotImplemented,
}) => {
  const [health, setHealth] = useState<SystemHealthData | null>(null);
  const [info, setInfo] = useState<SystemInfoData | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(false);
    try {
      const [h, i] = await Promise.all([
        apiClient.get<SystemHealthData>("/system/health"),
        apiClient.get<SystemInfoData>("/system/info"),
      ]);
      setHealth(h.data);
      setInfo(i.data);
    } catch {
      setLoadError(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const statusColor = (s?: string) => {
    if (s === "ok" || s === "loaded") return "text-primary";
    if (s === "degraded") return "text-accent-amber";
    return "text-muted-foreground";
  };

  const statusDot = (s?: string) => {
    if (s === "ok" || s === "loaded") return "bg-primary";
    if (s === "degraded") return "bg-accent-amber";
    return "bg-muted-foreground";
  };

  return (
    <section className="pt-8">
      <h2 className="text-xl font-bold text-foreground mb-6 border-l-4 border-primary pl-3">
        System Status &amp; Integrations
      </h2>

      {loadError && (
        <div className="mb-4 flex items-center justify-between bg-destructive/10 border border-destructive/30 rounded-xl p-3 text-sm text-destructive">
          <span>No disponible</span>
          <button type="button" onClick={() => void load()} className="text-xs font-bold">Reintentar</button>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {/* System Health */}
        <div className="bg-card rounded-xl p-6 border border-border shadow-xl flex flex-col gap-4">
          <h3 className="text-lg font-bold text-foreground mb-2 flex items-center gap-2">
            <span className="material-symbols-outlined text-primary">monitor_heart</span>
            System Health
          </h3>

          {loading ? (
            <p className="text-sm text-muted-foreground">Cargando...</p>
          ) : !health ? (
            <p className="text-sm text-muted-foreground">Sin datos</p>
          ) : (
            <div className="grid grid-cols-2 gap-3">
              <div className="bg-secondary rounded-lg p-3 border border-border">
                <p className="text-[11px] text-muted-foreground uppercase font-semibold">Status</p>
                <p className={`text-sm font-semibold ${statusColor(health.status)} flex items-center gap-1`}>
                  <span className={`w-1.5 h-1.5 rounded-full ${statusDot(health.status)}`} />
                  {health.status}
                </p>
              </div>
              <div className="bg-secondary rounded-lg p-3 border border-border">
                <p className="text-[11px] text-muted-foreground uppercase font-semibold">Version</p>
                <p className="text-sm font-bold text-foreground">{health.version ?? "—"}</p>
              </div>
              <div className="bg-secondary rounded-lg p-3 border border-border">
                <p className="text-[11px] text-muted-foreground uppercase font-semibold">Database</p>
                <p className={`text-sm font-semibold ${statusColor(health.database?.status)} flex items-center gap-1`}>
                  <span className={`w-1.5 h-1.5 rounded-full ${statusDot(health.database?.status)}`} />
                  {health.database?.status ?? "—"}
                </p>
                {health.database?.info && <p className="text-[11px] text-muted-foreground">{health.database.info}</p>}
              </div>
              <div className="bg-secondary rounded-lg p-3 border border-border">
                <p className="text-[11px] text-muted-foreground uppercase font-semibold">AI Engine</p>
                <p className={`text-sm font-semibold ${statusColor(health.ai_engine?.status)} flex items-center gap-1`}>
                  <span className={`w-1.5 h-1.5 rounded-full ${statusDot(health.ai_engine?.status)}`} />
                  {health.ai_engine?.status ?? "—"}
                </p>
                {health.ai_engine?.info && <p className="text-[11px] text-muted-foreground">{health.ai_engine.info}</p>}
              </div>
            </div>
          )}
        </div>

        {/* System Info / Stats */}
        <div className="bg-card rounded-xl p-6 border border-border shadow-xl flex flex-col gap-4">
          <h3 className="text-lg font-bold text-foreground mb-2 flex items-center gap-2">
            <span className="material-symbols-outlined text-primary">database</span>
            System Stats
          </h3>

          {loading ? (
            <p className="text-sm text-muted-foreground">Cargando...</p>
          ) : !info ? (
            <p className="text-sm text-muted-foreground">Sin datos</p>
          ) : (
            <div className="space-y-3">
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted-foreground">Análisis realizados</span>
                <span className="font-bold text-foreground">{info.estadisticas?.analisis_realizados ?? 0}</span>
              </div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted-foreground">Partidos registrados</span>
                <span className="font-bold text-foreground">{info.estadisticas?.partidos_registrados ?? 0}</span>
              </div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted-foreground">Usuarios</span>
                <span className="font-bold text-foreground">{info.estadisticas?.usuarios ?? 0}</span>
              </div>
              {info.ultimo_analisis && (
                <div className="pt-2 border-t border-border">
                  <p className="text-[11px] text-muted-foreground uppercase font-semibold">Último análisis</p>
                  <p className="text-sm text-foreground">{info.ultimo_analisis.partido}</p>
                  <p className="text-xs text-muted-foreground">{new Date(info.ultimo_analisis.fecha).toLocaleString()}</p>
                </div>
              )}
            </div>
          )}
        </div>

        {/* API Connections */}
        <div className="bg-card rounded-xl p-6 border border-border shadow-xl flex flex-col h-full">
          <h3 className="text-lg font-bold text-foreground mb-4 flex items-center gap-2">
            <span className="material-symbols-outlined text-primary">hub</span>
            API Connections
          </h3>
          <div className="space-y-4 flex-1">
            <div className="flex items-center justify-between p-3 bg-secondary rounded-lg border border-border">
              <div className="flex items-center gap-3">
                <span className="material-symbols-outlined text-foreground">sports_soccer</span>
                <span className="text-sm font-medium">API-Football</span>
              </div>
              <span className="px-2 py-1 bg-primary/20 text-primary text-xs font-bold rounded-md flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-primary" />
                Connected
              </span>
            </div>
            <div className="flex items-center justify-between p-3 bg-secondary rounded-lg border border-border">
              <div className="flex items-center gap-3">
                <span className="material-symbols-outlined text-foreground">show_chart</span>
                <span className="text-sm font-medium">Odds Provider</span>
              </div>
              <span className="px-2 py-1 bg-accent-amber/20 text-accent-amber text-xs font-bold rounded-md flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-accent-amber" />
                Config req.
              </span>
            </div>
          </div>
          <div className="pt-4">
            <label className="text-xs text-muted-foreground uppercase font-semibold">API Key (Football)</label>
            <div className="flex gap-2 mt-1">
              <input type="text" className="bg-secondary text-muted-foreground text-sm border border-border rounded-lg px-3 py-1.5 flex-1" disabled value="••••••••••••••••aB49" />
              <button type="button" onClick={onNotImplemented} className="text-primary hover:text-foreground text-xs font-bold uppercase px-2 transition-colors opacity-60" title="Próximamente">Update</button>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};

/* -------------------- SECCIÓN: ML ADMIN -------------------- */

interface MlStatusData {
  ok: boolean;
  model: string;
  model_path?: string;
  features_config_path?: string;
  error?: string;
}

interface MlMetricsData {
  ok: boolean;
  lines?: string[];
  message?: string;
}

const SettingsMlAdminSection: React.FC<SettingsActionProps> = ({
  onNotImplemented,
}) => {
  const [mlStatus, setMlStatus] = useState<MlStatusData | null>(null);
  const [mlMetrics, setMlMetrics] = useState<MlMetricsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [reloading, setReloading] = useState(false);
  const [reloadMsg, setReloadMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [s, m] = await Promise.all([
        apiClient.get<MlStatusData>("/ml/status"),
        apiClient.get<MlMetricsData>("/ml/metrics"),
      ]);
      setMlStatus(s.data);
      setMlMetrics(m.data);
    } catch {
      // endpoints might require admin
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const handleReload = async () => {
    setReloading(true);
    setReloadMsg(null);
    try {
      const res = await apiClient.post<{ ok: boolean; reloaded?: boolean }>("/ml/reload");
      setReloadMsg(res.data.ok ? "Modelo recargado" : "Error al recargar");
      await load();
    } catch {
      setReloadMsg("Error al recargar modelo");
    } finally {
      setReloading(false);
    }
  };

  return (
    <section className="pt-8 pb-10">
      <h2 className="text-xl font-bold text-foreground mb-6 border-l-4 border-primary pl-3 flex items-center justify-between">
        <span>Machine Learning Admin</span>
        <span className="text-xs font-normal text-muted-foreground bg-secondary px-3 py-1 rounded-full">
          {mlStatus?.model === "loaded" ? "Model Loaded" : "Model Status"}
        </span>
      </h2>

      {reloadMsg && (
        <div className="mb-4 bg-primary/10 border border-primary/30 rounded-xl p-3 text-sm text-primary flex items-center justify-between">
          <span>{reloadMsg}</span>
          <button type="button" onClick={() => setReloadMsg(null)} className="text-xs font-bold">Cerrar</button>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Model Overview */}
        <div className="lg:col-span-2 bg-gradient-to-br from-card to-muted rounded-xl p-6 border border-border shadow-xl relative overflow-hidden">
          <div className="absolute right-0 top-0 w-64 h-64 bg-primary/5 rounded-full blur-3xl -translate-y-1/2 translate-x-1/2" />
          <div className="relative z-10">
            <h3 className="text-lg font-bold text-foreground flex items-center gap-2">
              <span className="material-symbols-outlined text-primary">smart_toy</span>
              Modelo activo
            </h3>
            <p className="text-xs text-muted-foreground mt-1">
              Motor actual usado para generar recomendaciones en Fijini.ai.
            </p>

            {loading ? (
              <p className="mt-4 text-sm text-muted-foreground">Cargando status...</p>
            ) : !mlStatus ? (
              <p className="mt-4 text-sm text-muted-foreground">No se pudo obtener el status del modelo (requiere admin).</p>
            ) : (
              <div className="mt-4 space-y-3">
                <div className="flex items-center gap-3">
                  <span className={`w-2 h-2 rounded-full ${mlStatus.ok ? "bg-primary" : "bg-destructive"}`} />
                  <span className={`text-sm font-semibold ${mlStatus.ok ? "text-primary" : "text-destructive"}`}>
                    {mlStatus.model === "loaded" ? "Loaded" : "Not loaded"}
                  </span>
                </div>

                <div className="space-y-1 text-xs">
                  <p className="text-muted-foreground">
                    Model path: <span className="text-foreground font-semibold">{mlStatus.model_path ?? "—"}</span>
                  </p>
                  <p className="text-muted-foreground">
                    Features config: <span className="text-foreground font-semibold">{mlStatus.features_config_path ?? "—"}</span>
                  </p>
                  {mlStatus.error && (
                    <p className="text-destructive text-xs mt-1">{mlStatus.error}</p>
                  )}
                </div>
              </div>
            )}

            {/* Training log / metrics */}
            {!loading && mlMetrics && mlMetrics.ok && mlMetrics.lines && mlMetrics.lines.length > 0 && (
              <div className="mt-4">
                <p className="text-xs text-muted-foreground uppercase font-semibold mb-2">Training Log (últimas líneas)</p>
                <div className="bg-secondary rounded-lg p-3 border border-border max-h-40 overflow-y-auto">
                  <pre className="text-xs text-foreground whitespace-pre-wrap font-mono">
                    {mlMetrics.lines.slice(-20).join("\n")}
                  </pre>
                </div>
              </div>
            )}

            {!loading && mlMetrics && !mlMetrics.ok && mlMetrics.message && (
              <p className="mt-4 text-xs text-muted-foreground">{mlMetrics.message}</p>
            )}
          </div>
        </div>

        {/* Actions */}
        <div className="bg-card rounded-xl p-6 border border-border shadow-xl flex flex-col justify-between">
          <div>
            <h3 className="text-lg font-bold text-foreground mb-3 flex items-center gap-2">
              <span className="material-symbols-outlined text-primary">storage</span>
              Actions
            </h3>
          </div>
          <div className="mt-4 space-y-2">
            <button
              type="button"
              onClick={handleReload}
              disabled={reloading}
              className="w-full inline-flex items-center justify-center gap-2 text-sm bg-primary hover:bg-primary/85 text-primary-foreground font-semibold rounded-full py-2 transition-colors disabled:opacity-60"
            >
              <span className="material-symbols-outlined text-base">refresh</span>
              {reloading ? "Recargando..." : "Reload Model"}
            </button>
            <button
              type="button"
              onClick={onNotImplemented}
              className="w-full inline-flex items-center justify-center gap-2 text-sm border border-border bg-secondary text-foreground font-semibold rounded-full py-2 transition-colors hover:border-muted-foreground opacity-60"
              title="Próximamente"
            >
              <span className="material-symbols-outlined text-base">auto_fix_high</span>
              Retrain Model
            </button>
            <button
              type="button"
              onClick={() => void load()}
              className="w-full inline-flex items-center justify-center gap-2 text-xs text-muted-foreground hover:text-foreground hover:bg-accent rounded-full py-2 transition-colors"
            >
              <span className="material-symbols-outlined text-base">sync</span>
              Refresh Status
            </button>
          </div>
        </div>
      </div>
    </section>
  );
};

/* -------------------- PÁGINA PRINCIPAL -------------------- */

export const SettingsPage: React.FC = () => {
  const [settings, setSettings] = useSettings();
  const [searchParams, setSearchParams] = useSearchParams();
  const [notImplementedMessage, setNotImplementedMessage] = React.useState<string | null>(null);

  const updateSettings = (next: Partial<SettingsState>) => {
    setSettings((prev) => ({ ...prev, ...next }));
  };

  const tabParam = searchParams.get("tab");

  React.useEffect(() => {
    if (tabParam === "general" || tabParam === "system" || tabParam === "ml") {
      if (tabParam !== settings.activeTab) {
        setSettings((prev) => ({ ...prev, activeTab: tabParam }));
      }
    }
  }, [tabParam, settings.activeTab, setSettings]);

  const handleNotImplemented = () => {
    setNotImplementedMessage("No implementado: requiere contrato backend/OpenAPI");
  };

  return (
    <div className="min-h-full bg-background text-foreground">
      {/* Header local de Settings */}
      <header className="h-16 border-b border-border bg-background flex items-center justify-between px-8 flex-shrink-0">
        <div className="flex items-center gap-2 text-muted-foreground">
          <span className="material-symbols-outlined text-xl">home</span>
          <span className="text-xs mx-1">/</span>
          <span className="text-sm font-medium text-foreground">
            Settings &amp; Admin
          </span>
        </div>
        <div className="flex items-center gap-4">
          <span className="inline-flex" title="Próximamente">
            <button
              className="relative p-2 text-muted-foreground hover:text-foreground hover:bg-accent rounded-full transition-colors disabled:opacity-60 disabled:cursor-not-allowed"
              disabled
              aria-label="Notificaciones (Próximamente)"
            >
              <span className="material-symbols-outlined">notifications</span>
              <span className="absolute top-2 right-2 h-2 w-2 bg-destructive rounded-full border border-background" />
            </button>
          </span>
        </div>
      </header>

      {/* Contenido scrollable */}
      <div className="flex-1 overflow-y-auto p-8">
        <div className="max-w-6xl mx-auto space-y-8 pb-12">
          {notImplementedMessage && (
            <div className="flex items-start justify-between gap-3 bg-accent-amber/10 border border-accent-amber/30 rounded-xl p-3 text-sm text-accent-amber" role="alert">
              <span>{notImplementedMessage}</span>
              <button
                type="button"
                className="text-xs font-semibold text-accent-amber hover:text-foreground transition-colors"
                onClick={() => setNotImplementedMessage(null)}
                aria-label="Cerrar mensaje"
              >
                Cerrar
              </button>
            </div>
          )}
          {/* Título y contexto */}
          <section className="space-y-6">
            <div className="flex justify-between items-end">
              <div>
                <h2 className="text-3xl font-bold text-foreground tracking-tight">
                  Settings &amp; Admin
                </h2>
                <p className="text-sm text-muted-foreground mt-1">
                  Ajusta el comportamiento de Fijini.ai y administra el motor
                  de Machine Learning.
                </p>
              </div>
              <div className="text-right text-xs text-muted-foreground">
                <p>Entorno</p>
                <p className="font-semibold text-foreground">Production</p>
              </div>
            </div>

            {/* Tabs */}
            <SettingsTabs
              activeTab={settings.activeTab}
              onChange={(tab) => {
                if (tab !== settings.activeTab) {
                  updateSettings({ activeTab: tab });
                }
                if (searchParams.get("tab") !== tab) {
                  setSearchParams({ tab }, { replace: true });
                }
              }}
            />
          </section>

          {/* Contenido según tab activa */}
          {settings.activeTab === "general" && (
            <SettingsGeneralSection
              settings={settings}
              onUpdate={updateSettings}
            />
          )}
          {settings.activeTab === "system" && (
            <SettingsSystemSection onNotImplemented={handleNotImplemented} />
          )}
          {settings.activeTab === "ml" && (
            <SettingsMlAdminSection onNotImplemented={handleNotImplemented} />
          )}
        </div>
      </div>
    </div>
  );
};
