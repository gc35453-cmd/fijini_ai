import React, { useEffect } from "react";
import { useAuth } from "../../hooks/useAuth";
import { Button } from "../../components/ui/Button";

export const MePage: React.FC = () => {
  const { user, refreshMe, logout, isLoading } = useAuth();

  useEffect(() => {
    if (!user && !isLoading) {
      refreshMe().catch((error) => {
        console.error("Error al cargar /usuarios/me", error);
      });
    }
  }, [user, isLoading, refreshMe]);

  return (
    <div className="min-h-screen bg-slate-100 p-6">
      <div className="mx-auto max-w-2xl rounded-xl bg-white p-6 shadow">
        <div className="mb-4 flex items-center justify-between">
          <h1 className="text-xl font-semibold text-slate-900">Mi perfil</h1>
          <Button onClick={logout} variant="secondary">
            Cerrar sesión
          </Button>
        </div>
        {isLoading ? (
          <p className="text-sm text-slate-500">Cargando usuario...</p>
        ) : user ? (
          <pre className="rounded-md bg-slate-900 p-4 text-sm text-slate-100">
            {JSON.stringify(user, null, 2)}
          </pre>
        ) : (
          <p className="text-sm text-red-600">
            No se pudo cargar el usuario actual.
          </p>
        )}
      </div>
    </div>
  );
};
