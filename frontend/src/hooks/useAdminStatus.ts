import { useEffect, useMemo, useState } from "react";
import apiClient, { ApiError } from "../lib/apiClient";
import { readStorageWithLegacy, writeStorageAndClearLegacy } from "../lib/storage";
import { ADMIN_STATUS_KEY, LEGACY_ADMIN_STATUS_KEYS } from "../lib/storageKeys";
import { useAuth } from "./useAuth";

const rawAllowlist = import.meta.env.VITE_ADMIN_EMAILS as string | undefined;

type AdminCache = Record<string, boolean>;

const normalizeEmail = (value?: string | null): string => String(value ?? "").trim().toLowerCase();

const allowlist = new Set(
  String(rawAllowlist ?? "")
    .split(",")
    .map((item) => normalizeEmail(item))
    .filter(Boolean),
);

function readCache(): AdminCache {
  if (typeof window === "undefined") {
    return {};
  }

  try {
    const raw = readStorageWithLegacy(window.sessionStorage, ADMIN_STATUS_KEY, LEGACY_ADMIN_STATUS_KEYS);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as AdminCache;
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function writeCache(next: AdminCache) {
  if (typeof window === "undefined") {
    return;
  }

  try {
    writeStorageAndClearLegacy(
      window.sessionStorage,
      ADMIN_STATUS_KEY,
      JSON.stringify(next),
      LEGACY_ADMIN_STATUS_KEYS,
    );
  } catch {
    // Best-effort cache only.
  }
}

export function useAdminStatus() {
  const { user, isAuthenticated, isLoading } = useAuth();
  const email = useMemo(() => normalizeEmail(user?.email), [user?.email]);

  const [state, setState] = useState({
    isAdmin: false,
    isChecking: false,
  });

  useEffect(() => {
    if (!isAuthenticated || !email) {
      setState({ isAdmin: false, isChecking: false });
      return;
    }

    if (allowlist.has(email)) {
      setState({ isAdmin: true, isChecking: false });
      return;
    }

    const cache = readCache();
    if (email in cache) {
      setState({ isAdmin: Boolean(cache[email]), isChecking: false });
      return;
    }

    let cancelled = false;
    setState((prev) => ({ ...prev, isChecking: true }));

    void apiClient
      .get("/pipeline/scheduler")
      .then(() => {
        if (cancelled) return;
        const next = { ...readCache(), [email]: true };
        writeCache(next);
        setState({ isAdmin: true, isChecking: false });
      })
      .catch((error: unknown) => {
        if (cancelled) return;

        const status =
          error instanceof ApiError
            ? error.status
            : (error as { response?: { status?: number } })?.response?.status ?? null;

        const isAdmin = status != null && status !== 401 && status !== 403;
        const next = { ...readCache(), [email]: isAdmin };
        writeCache(next);
        setState({ isAdmin, isChecking: false });
      });

    return () => {
      cancelled = true;
    };
  }, [email, isAuthenticated]);

  return {
    isAdmin: state.isAdmin,
    isChecking: isLoading || state.isChecking,
  };
}
