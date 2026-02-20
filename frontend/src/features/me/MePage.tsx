import React, { useCallback, useEffect, useState } from "react";
import { useAuth } from "../../hooks/useAuth";
import { Button } from "../../components/ui/Button";

export const MePage: React.FC = () => {
  const { user, refreshMe, logout, isLoading } = useAuth();
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempted, setAttempted] = useState(false);

  const loadMe = useCallback(async () => {
    setAttempted(true);
    setLoadError(null);

    const u = await refreshMe();
    if (u == null) {
      setLoadError("No se pudo cargar el usuario actual.");
    }
  }, [refreshMe]);

  useEffect(() => {
    if (!user && !isLoading && !attempted) {
      setAttempted(true);
      void loadMe();
    }
  }, [user, isLoading, attempted, loadMe]);

  return (
    <div className="min-h-screen bg-background p-6">
      <div className="mx-auto max-w-2xl rounded-xl bg-card p-6 shadow border border-border">
        <div className="mb-4 flex items-center justify-between">
          <h1 className="text-xl font-semibold text-foreground">Mi perfil</h1>
          <Button onClick={logout} variant="secondary">
            Cerrar sesión
          </Button>
        </div>
        {loadError && (
          <div
            className="mb-4 flex items-start justify-between gap-4 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-destructive"
            role="alert"
          >
            <div className="text-sm">{loadError}</div>
            <Button
              onClick={() => {
                setAttempted(false);
                void loadMe();
              }}
              variant="secondary"
            >
              Reintentar
            </Button>
          </div>
        )}
        {isLoading ? (
          <p className="text-sm text-muted-foreground">Cargando usuario...</p>
        ) : user ? (
          <pre className="rounded-md bg-secondary p-4 text-sm text-foreground">
            {JSON.stringify(user, null, 2)}
          </pre>
        ) : loadError ? null : (
          <p className="text-sm text-muted-foreground">No hay usuario cargado.</p>
        )}
      </div>
    </div>
  );
};
