import React from "react";
import { ChevronRight, Globe2, Moon, Palette, ShieldCheck, Sun, Monitor } from "lucide-react";
import { useSettings } from "../../hooks/useSettings";
import { useTheme } from "../../providers/ThemeProvider";

const oddsOptions = [
  { value: "decimal", label: "Decimal" },
  { value: "fractional", label: "Fraccional" },
  { value: "american", label: "Americano" },
] as const;

const timezoneOptions = [
  { value: "America/Argentina/San_Juan", label: "Argentina (GMT-03:00)" },
  { value: "America/New_York", label: "Hora del Este (GMT-05:00)" },
  { value: "UTC", label: "UTC (GMT+00:00)" },
] as const;

export const AccountPage: React.FC = () => {
  const [settings, setSettings] = useSettings();
  const { theme, setTheme } = useTheme();

  return (
    <div className="page-enter space-y-8 px-6 py-8 lg:px-8">
      <div className="panel-strong rounded-[32px] p-8">
        <div className="eyebrow">
          Cuenta
        </div>
        <h1 className="mt-4 text-4xl font-semibold tracking-[-0.03em] text-white">
          Preferencias personales, sin ruido de sistema.
        </h1>
        <p className="mt-3 max-w-2xl text-sm leading-7 text-white/48">
          Esta vista queda reservada para lo que realmente afecta tu lectura del producto:
          apariencia, zona horaria, formato de cuotas y confirmación de apuestas.
        </p>
      </div>

      <div className="grid gap-5 xl:grid-cols-[1.1fr_0.9fr]">
        <section className="panel-base space-y-5 rounded-[28px] p-6">
          <div className="flex items-center gap-3">
            <div className="flex size-11 items-center justify-center rounded-2xl bg-primary/10 text-primary">
              <Palette className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-xl font-semibold text-foreground">Apariencia</h2>
              <p className="text-sm text-muted-foreground">Tema y densidad visual del producto.</p>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            {([
              ["light", "Claro", "Fondo limpio y enfoque editorial", Sun],
              ["dark", "Oscuro", "Contraste alto para sesiones largas", Moon],
              ["system", "Sistema", "Respeta la preferencia del dispositivo", Monitor],
            ] as const).map(([value, label, body, Icon]) => (
              <button
                key={value}
                type="button"
                onClick={() => setTheme(value as "light" | "dark" | "system")}
                className={`rounded-[24px] border p-4 text-left transition ${
                  theme === value
                    ? "border-primary bg-primary/8 text-foreground"
                    : "border-border/60 bg-card text-muted-foreground hover:border-primary/25 hover:text-foreground"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="text-sm font-semibold">{label}</span>
                  <Icon className="h-4 w-4" />
                </div>
                <p className="mt-3 text-xs leading-6">{body}</p>
              </button>
            ))}
          </div>
        </section>

        <section className="panel-base space-y-5 rounded-[28px] p-6">
          <div className="flex items-center gap-3">
            <div className="flex size-11 items-center justify-center rounded-2xl bg-primary/10 text-primary">
              <Globe2 className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-xl font-semibold text-foreground">Lectura del producto</h2>
              <p className="text-sm text-muted-foreground">Cómo se muestran cuotas y horarios.</p>
            </div>
          </div>

          <label className="block space-y-2 text-sm">
            <span className="font-medium text-foreground">Formato de cuotas</span>
            <select
              value={settings.oddsFormat}
              onChange={(event) =>
                setSettings((prev) => ({ ...prev, oddsFormat: event.target.value as typeof prev.oddsFormat }))
              }
              className="w-full rounded-2xl border border-border bg-background px-4 py-3 text-foreground outline-none transition focus:border-primary/40"
            >
              {oddsOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-2 text-sm">
            <span className="font-medium text-foreground">Zona horaria</span>
            <select
              value={settings.timezone}
              onChange={(event) =>
                setSettings((prev) => ({ ...prev, timezone: event.target.value as typeof prev.timezone }))
              }
              className="w-full rounded-2xl border border-border bg-background px-4 py-3 text-foreground outline-none transition focus:border-primary/40"
            >
              {timezoneOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        </section>
      </div>

      <section className="grid gap-5 lg:grid-cols-2">
        <div className="panel-base rounded-[28px] p-6">
          <div className="flex items-center gap-3">
            <div className="flex size-11 items-center justify-center rounded-2xl bg-primary/10 text-primary">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-xl font-semibold text-foreground">Confirmación</h2>
              <p className="text-sm text-muted-foreground">
                Control antes de marcar una apuesta como seguida.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() =>
              setSettings((prev) => ({
                ...prev,
                confirmBeforeRegisterBet: !prev.confirmBeforeRegisterBet,
              }))
            }
            className="mt-6 flex w-full items-center justify-between rounded-[24px] border border-border bg-background px-4 py-4 text-left transition hover:border-primary/25"
          >
            <div>
              <div className="text-sm font-semibold text-foreground">Confirmar antes de registrar</div>
              <div className="mt-1 text-xs text-muted-foreground">
                {settings.confirmBeforeRegisterBet
                  ? "Activo. Se pedirá confirmación antes de guardar."
                  : "Inactivo. El cambio se aplica de forma inmediata."}
              </div>
            </div>
            <ChevronRight className="h-4 w-4 text-muted-foreground" />
          </button>
        </div>

        <div className="rounded-[28px] border border-dashed border-primary/25 bg-primary/5 p-6">
          <div className="eyebrow">
            Fuera de esta vista
          </div>
          <p className="mt-4 text-xl font-semibold text-foreground">
            La parte operativa vive en admin.
          </p>
          <p className="mt-3 text-sm leading-7 text-muted-foreground">
            Health checks, tablas del sistema, papertrade, radar y análisis técnico ya no
            compiten con la experiencia del usuario final.
          </p>
        </div>
      </section>
    </div>
  );
};
