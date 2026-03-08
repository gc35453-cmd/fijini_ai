// src/features/auth/LoginPage.tsx
import React, { useEffect, useState } from "react";
import { useLocation, useNavigate, Link } from "react-router-dom";
import { useAuth } from "../../hooks/useAuth";
import { Button } from "../../components/ui/Button";

export const LoginPage: React.FC = () => {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [registeredSuccess, setRegisteredSuccess] = useState(false);
  const [loading, setLoading] = useState(false);
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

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
      // authApi.login devuelve TokenResponse con access_token
      await login({ username: email, password });

      navigate("/", { replace: true });
    } catch (err) {
      console.error(err);
      setError("Credenciales incorrectas o error de servidor");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-background">
      <div className="bg-card rounded-xl shadow-lg p-8 w-full max-w-md animate-scale-in">
        <h1 className="text-2xl font-bold mb-6 text-center text-card-foreground">
          Iniciar sesión en Fijini.ai
        </h1>

        {error && (
          <div className="mb-4 text-sm text-destructive bg-destructive/10 border border-destructive/20 rounded-md px-3 py-2">
            {error}
          </div>
        )}
        {registeredSuccess && (
          <div className="mb-4 text-sm text-primary bg-primary/10 border border-primary/20 rounded-md px-3 py-2">
            Registro exitoso. Ahora podés iniciar sesión.
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-card-foreground">
              Email
            </label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1 block w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground shadow-sm focus:outline-none focus:ring-2 focus:ring-ring focus:border-ring transition-all duration-200"
              autoComplete="email"
              required
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-card-foreground">
              Contraseña
            </label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1 block w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground shadow-sm focus:outline-none focus:ring-2 focus:ring-ring focus:border-ring transition-all duration-200"
              autoComplete="current-password"
              required
            />
          </div>

          <Button type="submit" className="w-full py-2.5" isLoading={loading}>
            Iniciar sesión
          </Button>
        </form>

        <div className="mt-6 text-center text-sm">
          <span className="text-muted-foreground">¿No tienes cuenta? </span>
          <Link
            to="/registro"
            className="text-primary hover:underline font-medium"
          >
            Regístrate
          </Link>
        </div>
      </div>
    </div>
  );
};
