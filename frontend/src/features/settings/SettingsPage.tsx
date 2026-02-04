import React from "react";
import { useSearchParams } from "react-router-dom";
import { useSettings, type SettingsState, type SettingsTabId } from "../../hooks/useSettings";

interface SettingsTabsProps {
  activeTab: SettingsTabId;
  onChange: (tab: SettingsTabId) => void;
}

const SettingsTabs: React.FC<SettingsTabsProps> = ({ activeTab, onChange }) => {
  return (
    <div className="border-b border-[#262e54]">
      <div className="flex gap-8">
        {/* General */}
        <button
          type="button"
          onClick={() => onChange("general")}
          className={
            "pb-4 border-b-2 text-sm px-2 flex items-center gap-2 transition-colors " +
            (activeTab === "general"
              ? "border-primary text-primary font-bold"
              : "border-transparent text-text-secondary hover:text-white hover:border-primary/40 font-medium")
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
              : "border-transparent text-text-secondary hover:text-white hover:border-primary/40 font-medium")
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
              : "border-transparent text-text-secondary hover:text-white hover:border-primary/40 font-medium")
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

const SettingsGeneralSection: React.FC<SettingsGeneralSectionProps> = ({
  settings,
  onUpdate,
}) => {
  return (
    <section className="pt-8">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Card: Apariencia y UX */}
        <div className="bg-card-dark rounded-xl p-6 border border-white/5 shadow-xl space-y-4">
          <div className="flex items-center justify-between gap-3">
            <div>
              <h3 className="text-lg font-bold text-white flex items-center gap-2">
                <span className="material-symbols-outlined text-primary">
                  palette
                </span>
                Apariencia &amp; UX
              </h3>
              <p className="text-xs text-text-secondary mt-1">
                Ajustes visuales que afectan a toda la interfaz de Fijini.ai.
              </p>
            </div>
            <span className="px-2 py-1 rounded-full bg-[#1c2242] text-[11px] text-text-secondary border border-white/10">
              Global
            </span>
          </div>

          <div className="space-y-4 pt-2">
            {/* Toggle: Modo oscuro */}
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-sm font-medium text-white">Modo oscuro</p>
                <p className="text-xs text-text-secondary">
                  Mantener siempre el tema oscuro activado.
                </p>
              </div>
              <button
                type="button"
                onClick={() => onUpdate({ darkMode: !settings.darkMode })}
                className={`relative inline-flex h-6 w-11 items-center rounded-full border ${
                  settings.darkMode
                    ? "bg-primary/30 border-primary/60"
                    : "bg-[#1c2242] border-white/10"
                }`}
              >
                <span
                  className={`inline-block h-5 w-5 rounded-full transition-transform ${
                    settings.darkMode
                      ? "bg-primary translate-x-5 shadow-[0_0_8px_rgba(40,182,132,0.8)]"
                      : "bg-white translate-x-1"
                  }`}
                />
              </button>
            </div>

            {/* Toggle: Modo compacto */}
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-sm font-medium text-white">Modo compacto</p>
                <p className="text-xs text-text-secondary">
                  Reduce padding y tamaños para ver más información en pantalla.
                </p>
              </div>
              <button
                type="button"
                onClick={() => onUpdate({ compactMode: !settings.compactMode })}
                className={`relative inline-flex h-6 w-11 items-center rounded-full border ${
                  settings.compactMode
                    ? "bg-primary/30 border-primary/60"
                    : "bg-[#1c2242] border-white/10"
                }`}
              >
                <span
                  className={`inline-block h-5 w-5 rounded-full transition-transform ${
                    settings.compactMode
                      ? "bg-primary translate-x-5 shadow-[0_0_8px_rgba(40,182,132,0.8)]"
                      : "bg-white translate-x-1"
                  }`}
                />
              </button>
            </div>

            {/* Select: Formato de cuotas */}
            <div className="space-y-1 pt-1">
              <label className="text-xs font-semibold text-text-secondary uppercase tracking-wider">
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
                  className="w-full bg-[#1c2242] border border-white/10 text-white text-sm rounded-lg pr-9 pl-3 py-2 focus:outline-none focus:ring-2 focus:ring-primary focus:border-primary appearance-none"
                >
                  <option value="decimal">Decimal (1.85)</option>
                  <option value="fractional">Fraccional (17/20)</option>
                  <option value="american">Americano (-120)</option>
                </select>
                <span className="material-symbols-outlined absolute right-2 top-1/2 -translate-y-1/2 text-text-secondary text-base pointer-events-none">
                  expand_more
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Card: Comportamiento de la app */}
        <div className="bg-card-dark rounded-xl p-6 border border-white/5 shadow-xl space-y-4">
          <div>
            <h3 className="text-lg font-bold text-white flex items-center gap-2">
              <span className="material-symbols-outlined text-primary">
                tune
              </span>
              Comportamiento de la app
            </h3>
            <p className="text-xs text-text-secondary mt-1">
              Define cómo responde Fijini.ai cuando entras al sistema.
            </p>
          </div>

          <div className="space-y-4 pt-2">
            {/* Select: Página inicial */}
            <div className="space-y-1">
              <label className="text-xs font-semibold text-text-secondary uppercase tracking-wider">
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
                  className="w-full bg-[#1c2242] border border-white/10 text-white text-sm rounded-lg pr-9 pl-3 py-2 focus:outline-none focus:ring-2 focus:ring-primary focus:border-primary appearance-none"
                >
                  <option value="dashboard">Dashboard</option>
                  <option value="partidos">Lista de Partidos</option>
                  <option value="apuestas">Apuestas recomendadas</option>
                </select>
                <span className="material-symbols-outlined absolute right-2 top-1/2 -translate-y-1/2 text-text-secondary text-base pointer-events-none">
                  expand_more
                </span>
              </div>
            </div>

            {/* Select: Zona horaria */}
            <div className="space-y-1">
              <label className="text-xs font-semibold text-text-secondary uppercase tracking-wider">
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
                  className="w-full bg-[#1c2242] border border-white/10 text-white text-sm rounded-lg pr-9 pl-3 py-2 focus:outline-none focus:ring-2 focus:ring-primary focus:border-primary appearance-none"
                >
                  <option value="America/Argentina/San_Juan">
                    (GMT-03:00) Argentina
                  </option>
                  <option value="America/New_York">
                    (GMT-05:00) Eastern Time
                  </option>
                  <option value="UTC">(GMT+00:00) UTC</option>
                </select>
                <span className="material-symbols-outlined absolute right-2 top-1/2 -translate-y-1/2 text-text-secondary text-base pointer-events-none">
                  expand_more
                </span>
              </div>
            </div>

            {/* Toggle: Confirmar apuestas */}
            <div className="flex items-center justify-between gap-3 pt-1">
              <div>
                <p className="text-sm font-medium text-white">
                  Confirmar antes de registrar apuesta
                </p>
                <p className="text-xs text-text-secondary">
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
                    : "bg-[#1c2242] border-white/10"
                }`}
              >
                <span
                  className={`inline-block h-5 w-5 rounded-full transition-transform ${
                    settings.confirmBeforeRegisterBet
                      ? "bg-primary translate-x-5 shadow-[0_0_8px_rgba(40,182,132,0.8)]"
                      : "bg-white translate-x-1"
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

const SettingsSystemSection: React.FC<SettingsActionProps> = ({
  onNotImplemented,
}) => {
  return (
    <section className="pt-8">
      <h2 className="text-xl font-bold text-white mb-6 border-l-4 border-primary pl-3">
        System Status &amp; Integrations
      </h2>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {/* API Connections */}
        <div className="bg-card-dark rounded-xl p-6 border border-white/5 shadow-xl flex flex-col h-full">
          <h3 className="text-lg font-bold text-white mb-4 flex items-center gap-2">
            <span className="material-symbols-outlined text-primary">hub</span>
            API Connections
          </h3>
          <div className="space-y-4 flex-1">
            {/* API Football */}
            <div className="flex items-center justify-between p-3 bg-[#1c2242] rounded-lg border border-white/5">
              <div className="flex items-center gap-3">
                <span className="material-symbols-outlined text-white">
                  sports_soccer
                </span>
                <span className="text-sm font-medium">API-Football</span>
              </div>
              <span className="px-2 py-1 bg-green-500/20 text-green-400 text-xs font-bold rounded-md flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-green-400" />
                Connected
              </span>
            </div>

            {/* SofaScore / Scraper */}
            <div className="flex items-center justify-between p-3 bg-[#1c2242] rounded-lg border border-white/5">
              <div className="flex items-center gap-3">
                <span className="material-symbols-outlined text-white">
                  bar_chart
                </span>
                <span className="text-sm font-medium">Scraper SofaScore</span>
              </div>
              <span className="px-2 py-1 bg-amber-500/20 text-amber-300 text-xs font-bold rounded-md flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-amber-300" />
                Partial
              </span>
            </div>

            {/* Odds Provider */}
            <div className="flex items-center justify-between p-3 bg-[#1c2242] rounded-lg border border-white/5">
              <div className="flex items-center gap-3">
                <span className="material-symbols-outlined text-white">
                  show_chart
                </span>
                <span className="text-sm font-medium">Odds Provider</span>
              </div>
              <span className="px-2 py-1 bg-yellow-500/20 text-yellow-400 text-xs font-bold rounded-md flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-yellow-400" />
                Config req.
              </span>
            </div>
          </div>

          {/* API key placeholder */}
          <div className="pt-4">
            <label className="text-xs text-text-secondary uppercase font-semibold">
              API Key (Football)
            </label>
            <div className="flex gap-2 mt-1">
              <input
                type="text"
                className="bg-[#1c2242] text-text-secondary text-sm border border-white/10 rounded-lg px-3 py-1.5 flex-1"
                disabled
                title="Próximamente"
                value="••••••••••••••••aB49"
              />
              <button
                type="button"
                onClick={onNotImplemented}
                className="text-primary hover:text-white text-xs font-bold uppercase px-2 transition-colors disabled:opacity-60 disabled:cursor-not-allowed opacity-60"
                title="Próximamente"
              >
                Update
              </button>
            </div>
          </div>
        </div>

        {/* System Health */}
        <div className="bg-card-dark rounded-xl p-6 border border-white/5 shadow-xl flex flex-col gap-4">
          <h3 className="text-lg font-bold text-white mb-2 flex items-center gap-2">
            <span className="material-symbols-outlined text-primary">
              monitor_heart
            </span>
            System Health
          </h3>
          <p className="text-xs text-text-secondary">
            Estado general del backend, base de datos y tareas programadas.
          </p>

          <div className="grid grid-cols-2 gap-3 pt-2">
            <div className="bg-[#1c2242] rounded-lg p-3 border border-white/5">
              <p className="text-[11px] text-text-secondary uppercase font-semibold">
                CPU Load
              </p>
              <p className="text-lg font-bold text-white">21%</p>
              <p className="text-[11px] text-text-secondary">
                Promedio últimos 5 min.
              </p>
            </div>
            <div className="bg-[#1c2242] rounded-lg p-3 border border-white/5">
              <p className="text-[11px] text-text-secondary uppercase font-semibold">
                Memoria
              </p>
              <p className="text-lg font-bold text-white">3.1 GB</p>
              <p className="text-[11px] text-text-secondary">
                De 8 GB asignados.
              </p>
            </div>
            <div className="bg-[#1c2242] rounded-lg p-3 border border-white/5">
              <p className="text-[11px] text-text-secondary uppercase font-semibold">
                DB Status
              </p>
              <p className="text-sm font-semibold text-emerald-400 flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                Online
              </p>
              <p className="text-[11px] text-text-secondary">
                SQLite / fijini.db
              </p>
            </div>
            <div className="bg-[#1c2242] rounded-lg p-3 border border-white/5">
              <p className="text-[11px] text-text-secondary uppercase font-semibold">
                Scheduler
              </p>
              <p className="text-sm font-semibold text-amber-300 flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-amber-300" />
                Parcial
              </p>
              <p className="text-[11px] text-text-secondary">
                Revisar tareas pendientes.
              </p>
            </div>
          </div>
        </div>

        {/* Storage & Logs */}
        <div className="bg-card-dark rounded-xl p-6 border border-white/5 shadow-xl flex flex-col justify-between">
          <div>
            <h3 className="text-lg font-bold text-white mb-2 flex items-center gap-2">
              <span className="material-symbols-outlined text-primary">
                database
              </span>
              Storage &amp; Logs
            </h3>
            <p className="text-xs text-text-secondary">
              Uso de disco de la base local y políticas de limpieza de logs.
            </p>

            <div className="mt-4 space-y-3">
              <div className="flex items-center justify-between text-sm">
                <span className="text-text-secondary">Base de datos</span>
                <span className="font-medium text-white">412 MB</span>
              </div>
              <div className="w-full h-1.5 rounded-full bg-[#1c2242] overflow-hidden">
                <div className="h-full w-2/5 bg-primary" />
              </div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-text-secondary">Logs</span>
                <span className="font-medium text-white">75 MB</span>
              </div>
              <div className="w-full h-1.5 rounded-full bg-[#1c2242] overflow-hidden">
                <div className="h-full w-1/5 bg-primary/70" />
              </div>
            </div>
          </div>

          <button
            type="button"
            className="mt-5 inline-flex items-center justify-center gap-2 text-xs font-semibold text-text-secondary hover:text-white px-3 py-2 rounded-full border border-white/10 hover:border-primary/60 transition-colors disabled:opacity-60 disabled:cursor-not-allowed opacity-60"
            onClick={onNotImplemented}
            title="Próximamente"
          >
            <span className="material-symbols-outlined text-sm">
              auto_delete
            </span>
            Limpiar logs antiguos
          </button>
        </div>
      </div>
    </section>
  );
};

/* -------------------- SECCIÓN: ML ADMIN -------------------- */

const SettingsMlAdminSection: React.FC<SettingsActionProps> = ({
  onNotImplemented,
}) => {
  return (
    <section className="pt-8 pb-10">
      <h2 className="text-xl font-bold text-white mb-6 border-l-4 border-primary pl-3 flex items-center justify-between">
        <span>Machine Learning Admin</span>
        <span className="text-xs font-normal text-text-secondary bg-[#1c2242] px-3 py-1 rounded-full">
          v2.0 Model Engine
        </span>
      </h2>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Model Overview */}
        <div className="lg:col-span-2 bg-gradient-to-br from-card-dark to-[#101632] rounded-xl p-6 border border-white/5 shadow-xl relative overflow-hidden">
          <div className="absolute right-0 top-0 w-64 h-64 bg-primary/5 rounded-full blur-3xl -translate-y-1/2 translate-x-1/2" />
          <div className="relative z-10 flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
            <div>
              <h3 className="text-lg font-bold text-white flex items-center gap-2">
                <span className="material-symbols-outlined text-primary">
                  smart_toy
                </span>
                Modelo activo
              </h3>
              <p className="text-xs text-text-secondary mt-1">
                Motor actual usado para generar recomendaciones en Fijini.ai.
              </p>
              <div className="mt-3 space-y-1 text-xs">
                <p className="text-text-secondary">
                  Nombre modelo:{" "}
                  <span className="text-white font-semibold">
                    fijini_xgboost_v2.joblib
                  </span>
                </p>
                <p className="text-text-secondary">
                  Entrenado con:{" "}
                  <span className="text-white">historical_data.csv</span>
                </p>
                <p className="text-text-secondary">
                  Último entrenamiento:{" "}
                  <span className="text-white">2025-11-30 18:42</span>
                </p>
              </div>
            </div>

            <div className="flex gap-6">
              <div className="text-right">
                <p className="text-xs text-text-secondary uppercase">
                  Accuracy
                </p>
                <p className="text-xl font-bold text-white">78.6%</p>
                <p className="text-[11px] text-text-secondary">
                  Validación cruzada (cv=5)
                </p>
              </div>
              <div className="w-px bg-white/10 h-12" />
              <div className="text-right">
                <p className="text-xs text-text-secondary uppercase">
                  Hit Rate
                </p>
                <p className="text-xl font-bold text-primary">64.2%</p>
                <p className="text-[11px] text-text-secondary">
                  Sobre apuestas PRO
                </p>
              </div>
              <div className="w-px bg-white/10 h-12" />
              <div className="text-right">
                <p className="text-xs text-text-secondary uppercase">ROI</p>
                <p className="text-xl font-bold text-white">+12.4%</p>
                <p className="text-[11px] text-text-secondary">
                  Simulación bankroll fija
                </p>
              </div>
            </div>
          </div>
        </div>

        {/* Datasets / acciones */}
        <div className="bg-card-dark rounded-xl p-6 border border-white/5 shadow-xl flex flex-col justify-between">
          <div>
            <h3 className="text-lg font-bold text-white mb-3 flex items-center gap-2">
              <span className="material-symbols-outlined text_primary">
                storage
              </span>
              Datasets
            </h3>
            <div className="bg-[#1c2242] rounded-lg p-4 border border-white/5 space-y-2 text-sm">
              <div className="flex items-center justify-between">
                <span className="text-text-secondary">Archivo</span>
                <span className="text-white font_medium">
                  historical_data.csv
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-text-secondary">Registros</span>
                <span className="text-white font_medium">~ 5.2k</span>
              </div>
            </div>
          </div>
          <div className="mt-4 space-y-2">
            <button
              type="button"
              onClick={onNotImplemented}
              className="w-full inline-flex items-center justify-center gap-2 text-sm bg-primary hover:bg-primary-hover text-[#070a13] font-semibold rounded-full py-2 transition-colors disabled:opacity-60 disabled:cursor-not-allowed opacity-60"
              title="Próximamente"
            >
              <span className="material-symbols-outlined text-base">
                auto_fix_high
              </span>
              Retrain modelo
            </button>
            <button
              type="button"
              onClick={onNotImplemented}
              className="w-full inline-flex items-center justify-center gap-2 text-xs text-text-secondary hover:text-white hover:bg-white/5 rounded-full py-2 transition-colors disabled:opacity-60 disabled:cursor-not-allowed opacity-60"
              title="Próximamente"
            >
              <span className="material-symbols-outlined text_base">
                file_download
              </span>
              Exportar métricas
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
    <div className="min-h-full bg-background-dark text-white">
      {/* Header local de Settings */}
      <header className="h-16 border-b border-[#262e54] bg-[#070a13] flex items-center justify-between px-8 flex-shrink-0">
        <div className="flex items-center gap-2 text-text-secondary">
          <span className="material-symbols-outlined text-xl">home</span>
          <span className="text-xs mx-1">/</span>
          <span className="text_sm font_medium text-white">
            Settings &amp; Admin
          </span>
        </div>
        <div className="flex items-center gap-4">
          <span className="inline-flex" title="Próximamente">
            <button
              className="relative p-2 text-text-secondary hover:text-white hover:bg-[#262e54] rounded-full transition-colors disabled:opacity-60 disabled:cursor-not-allowed"
              disabled
              aria-label="Notificaciones (Próximamente)"
            >
              <span className="material-symbols-outlined">notifications</span>
              <span className="absolute top-2 right-2 h-2 w-2 bg-red-500 rounded-full border border-[#070a13]" />
            </button>
          </span>
        </div>
      </header>

      {/* Contenido scrollable */}
      <div className="flex-1 overflow-y-auto p-8">
        <div className="max-w-6xl mx-auto space-y-8 pb-12">
          {notImplementedMessage && (
            <div className="flex items-start justify-between gap-3 bg-amber-500/10 border border-amber-500/30 rounded-xl p-3 text-sm text-amber-200" role="alert">
              <span>{notImplementedMessage}</span>
              <button
                type="button"
                className="text-xs font-semibold text-amber-200 hover:text-white transition-colors"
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
                <h2 className="text-3xl font-bold text-white tracking-tight">
                  Settings &amp; Admin
                </h2>
                <p className="text-sm text-text-secondary mt-1">
                  Ajusta el comportamiento de Fijini.ai y administra el motor
                  de Machine Learning.
                </p>
              </div>
              <div className="text-right text-xs text-text-secondary">
                <p>Entorno</p>
                <p className="font-semibold text-white">Production</p>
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
