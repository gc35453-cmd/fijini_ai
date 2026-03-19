import React, { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ShieldCheck, Sparkles, TrendingUp } from "lucide-react";
import { useAuth } from "../../hooks/useAuth";
import { ApiError } from "../../lib/apiClient";

const proofPoints = [
  "Centro de control con estado diario y lectura operativa del sistema.",
  "Picks con valor estimado, probabilidad calibrada y contexto suficiente.",
  "Rendimiento con ROI, CLV, calibración e historial verificable.",
];

export const LoginPage: React.FC = () => {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [registeredSuccess, setRegisteredSuccess] = useState(false);
  const [loading, setLoading] = useState(false);
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const resolveLoginErrorMessage = (err: unknown): string => {
    if (err instanceof ApiError) {
      const detail =
        err.data &&
        typeof err.data === "object" &&
        "detail" in err.data &&
        typeof (err.data as { detail?: unknown }).detail === "string"
          ? (err.data as { detail: string }).detail
          : null;

      if (detail) {
        return detail;
      }

      if (err.code === "ERR_NETWORK") {
        return "No se pudo conectar con la API de Avenor.ai.";
      }
    }

    if (err instanceof Error && err.message === "Failed to refresh user after login.") {
      return "El login fue aceptado, pero la sesión no pudo inicializarse. Revisá la configuración de la API.";
    }

    return "No se pudo iniciar sesión. Revisa tus credenciales o intenta más tarde.";
  };

  useEffect(() => {
    const state = location.state as { registered?: boolean } | null;
    if (state?.registered) {
      setRegisteredSuccess(true);
      navigate("/login", { replace: true, state: null });
    }
  }, [location.state, navigate]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);

    try {
      await login({ username: email, password });
      navigate("/app/dashboard", { replace: true });
    } catch (err) {
      console.error(err);
      setError(resolveLoginErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#08111d] px-6 py-8">
      <div className="page-enter mx-auto flex w-full max-w-6xl items-stretch overflow-hidden rounded-[36px] border border-white/8 bg-[#0b1627] shadow-[0_40px_140px_rgba(0,0,0,0.48)]">
        <section className="hidden w-[47%] flex-col justify-between bg-[linear-gradient(180deg,_rgba(7,18,31,1)_0%,_rgba(10,24,41,1)_100%)] p-10 text-white lg:flex">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full border border-primary/20 bg-primary/10 px-4 py-2 text-xs font-medium uppercase tracking-[0.22em] text-primary">
              <Sparkles className="h-4 w-4" />
              Avenor.ai
            </div>
            <div className="mt-3 text-[10px] uppercase tracking-[0.2em] text-white/28">
              by Acrenor Quant
            </div>
            <h1 className="mt-8 text-5xl font-semibold leading-[0.94] tracking-[-0.045em]">
              Acceso claro
              <br />
              a la plataforma.
            </h1>
            <p className="mt-5 max-w-md text-base leading-8 text-white/46">
              Señales claras, rendimiento visible y una interfaz hecha para leer
              el mercado sin ruido operativo.
            </p>
          </div>

          <div className="space-y-3">
            {proofPoints.map((point, index) => (
              <div
                key={point}
                className="rounded-[26px] border border-white/8 bg-white/[0.03] px-5 py-4"
              >
                <div className="text-[11px] uppercase tracking-[0.22em] text-primary/55">
                  Lectura {index + 1}
                </div>
                <div className="mt-2 text-sm leading-7 text-white/64">{point}</div>
              </div>
            ))}
          </div>
        </section>

        <section className="flex flex-1 items-center justify-center bg-[linear-gradient(180deg,_rgba(13,26,43,0.96)_0%,_rgba(11,20,33,0.98)_100%)] p-6 md:p-10">
          <div className="w-full max-w-md">
            <div className="mb-6 flex items-center justify-between gap-4 rounded-full border border-white/8 bg-white/[0.03] px-4 py-3 text-sm text-white/52">
              <span>Acceso institucional a Avenor.ai</span>
              <Link to="/registro" className="font-medium text-white transition hover:text-primary">
                Crear cuenta
              </Link>
            </div>

            <div className="panel-strong rounded-[32px] p-8">
              <div className="mb-8 flex items-start justify-between gap-4">
                <div>
                  <div className="text-xs font-semibold uppercase tracking-[0.24em] text-primary/90">
                    Acceso
                  </div>
                  <h2 className="mt-3 text-3xl font-semibold tracking-[-0.03em] text-white">
                    Iniciar sesión
                  </h2>
                  <p className="mt-2 text-sm leading-7 text-white/40">
                    Entrá a tus picks, a tu lectura diaria y a tu historial de rendimiento.
                  </p>
                </div>
                <div className="flex size-12 items-center justify-center rounded-2xl bg-primary/15 text-primary">
                  <TrendingUp className="h-5 w-5" />
                </div>
              </div>

              {error && (
                <div className="mb-4 rounded-2xl border border-red-400/20 bg-red-400/10 px-4 py-3 text-sm text-red-400">
                  {error}
                </div>
              )}
              {registeredSuccess && (
                <div className="mb-4 rounded-2xl border border-primary/20 bg-primary/10 px-4 py-3 text-sm text-primary">
                  Registro exitoso. Ya puedes entrar.
                </div>
              )}

              <form onSubmit={handleSubmit} className="space-y-4">
                <label className="block space-y-2">
                  <span className="text-sm font-medium text-white/80">Email</span>
                  <input
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="block w-full rounded-2xl border border-white/10 bg-white/[0.04] px-4 py-3 text-sm text-white shadow-sm outline-none transition placeholder:text-white/25 focus:border-primary/40 focus:bg-white/[0.06]"
                    autoComplete="email"
                    required
                  />
                </label>

                <label className="block space-y-2">
                  <span className="text-sm font-medium text-white/80">Contraseña</span>
                  <input
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="block w-full rounded-2xl border border-white/10 bg-white/[0.04] px-4 py-3 text-sm text-white shadow-sm outline-none transition placeholder:text-white/25 focus:border-primary/40 focus:bg-white/[0.06]"
                    autoComplete="current-password"
                    required
                  />
                </label>

                <button
                  type="submit"
                  disabled={loading}
                  className="mt-2 flex w-full items-center justify-center gap-2 rounded-2xl bg-primary py-3 text-sm font-medium text-primary-foreground shadow-sm transition hover:bg-primary/90 active:scale-[0.98] disabled:opacity-50"
                >
                  {loading && (
                    <span className="h-4 w-4 animate-spin rounded-full border-2 border-primary-foreground/30 border-t-primary-foreground" />
                  )}
                  Entrar a Avenor.ai
                </button>
              </form>

              <div className="mt-6 flex items-center justify-between gap-4 rounded-2xl border border-white/8 bg-white/[0.03] px-4 py-3 text-sm">
                <div className="flex items-center gap-2 text-white/40">
                  <ShieldCheck className="h-4 w-4 text-primary/70" />
                  Alta abierta
                </div>
                <Link to="/registro" className="font-medium text-white transition hover:text-primary">
                  Crear cuenta
                </Link>
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
};
