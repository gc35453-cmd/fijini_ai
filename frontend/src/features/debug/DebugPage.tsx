import React from "react";

export const DebugPage: React.FC = () => {
  return (
    <div className="min-h-screen bg-slate-100 p-6">
      <div className="mx-auto max-w-3xl rounded-xl bg-white p-6 shadow">
        <h1 className="text-2xl font-semibold text-slate-900">Debug API</h1>
        <p className="mt-2 text-sm text-slate-600">
          Esta pantalla se completa en el siguiente paso con llamadas reales a
          la API.
        </p>
      </div>
    </div>
  );
};
