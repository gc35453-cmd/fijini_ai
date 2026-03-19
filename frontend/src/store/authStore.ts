import { apiClient, configureApiClient } from "../lib/apiClient.js";
import type { TokenResponse, Usuario } from "../types";

export type AuthState = {
  token: string | null;
  user: Usuario | null;
  isLoading: boolean;
};

export type AuthSnapshot = AuthState & {
  isAuthenticated: boolean;
};

type Listener = () => void;

const TOKEN_KEY = "access_token";
const ME_TIMEOUT_MS = 7000;
const ME_FAILURE_COOLDOWN_MS = 10_000;

let refreshMeInFlight: Promise<Usuario | null> | null = null;
let refreshMeInFlightToken: string | null = null;
let refreshMeCooldownUntilMs = 0;
let refreshMeCooldownToken: string | null = null;

const listeners = new Set<Listener>();

const getStoredToken = () => {
  if (typeof window === "undefined") {
    return null;
  }
  return window.localStorage.getItem(TOKEN_KEY);
};

let state: AuthState = {
  token: getStoredToken(),
  user: null,
  isLoading: true,
};

const emit = () => {
  for (const listener of listeners) {
    listener();
  }
};

const setState = (partial: Partial<AuthState>) => {
  state = { ...state, ...partial };
  emit();
};

const persistToken = (token: string | null) => {
  if (typeof window === "undefined") {
    return;
  }
  if (token) {
    window.localStorage.setItem(TOKEN_KEY, token);
  } else {
    window.localStorage.removeItem(TOKEN_KEY);
  }
};

export const logout = () => {
  persistToken(null);
  setState({ token: null, user: null, isLoading: false });
};

const getToken = () => state.token;

const onAuthError = () => {
  logout();
  if (typeof window !== "undefined" && window.location.pathname !== "/login") {
    window.location.assign("/login");
  }
};

configureApiClient({ getToken, onAuthError });

export const refreshMe = async () => {
  const token = state.token;
  if (!token) {
    setState({ user: null, isLoading: false });
    return null;
  }

  if (refreshMeInFlight && refreshMeInFlightToken === token) {
    return refreshMeInFlight;
  }

  if (
    refreshMeCooldownToken === token &&
    Date.now() < refreshMeCooldownUntilMs
  ) {
    // Keep the app usable (avoid bouncing ProtectedRoute back to "Cargando...").
    if (state.isLoading) {
      setState({ isLoading: false });
    }
    return null;
  }

  setState({ isLoading: true });
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), ME_TIMEOUT_MS);

  const tokenAtStart = token;
  refreshMeInFlightToken = tokenAtStart;
  refreshMeInFlight = (async () => {
    try {
      const { data } = await apiClient.get<Usuario>("/usuarios/me", {
        signal: controller.signal,
      });
      if (state.token !== tokenAtStart) {
        // Token changed (logout/login) while request was in-flight; ignore stale result.
        if (refreshMeInFlightToken === tokenAtStart && state.isLoading) {
          setState({ isLoading: false });
        }
        return null;
      }
      refreshMeCooldownUntilMs = 0;
      refreshMeCooldownToken = null;
      setState({ user: data, isLoading: false });
      return data;
    } catch (error) {
      if (state.token !== tokenAtStart) {
        // Token changed (logout/login) while request was in-flight; ignore stale failure.
        if (refreshMeInFlightToken === tokenAtStart && state.isLoading) {
          setState({ isLoading: false });
        }
        return null;
      }
      refreshMeCooldownUntilMs = Date.now() + ME_FAILURE_COOLDOWN_MS;
      refreshMeCooldownToken = tokenAtStart;
      setState({ user: null, isLoading: false });
      return null;
    } finally {
      clearTimeout(timeoutId);
      if (refreshMeInFlightToken === tokenAtStart) {
        refreshMeInFlight = null;
        refreshMeInFlightToken = null;
      }
    }
  })();

  return refreshMeInFlight;
};

export const login = async (credentials: {
  username: string;
  password: string;
  grant_type?: "password";
  scope?: string;
  client_id?: string | null;
  client_secret?: string | null;
}): Promise<TokenResponse> => {
  setState({ isLoading: true });

  const params = new URLSearchParams();
  params.set("username", credentials.username);
  params.set("password", credentials.password);

  if (credentials.grant_type) {
    params.set("grant_type", credentials.grant_type);
  }
  if (credentials.scope) {
    params.set("scope", credentials.scope);
  }
  if (credentials.client_id !== undefined) {
    params.set("client_id", credentials.client_id ?? "");
  }
  if (credentials.client_secret !== undefined) {
    params.set("client_secret", credentials.client_secret ?? "");
  }

  try {
    const { data } = await apiClient.post<TokenResponse>(
      "/usuarios/login",
      params,
      {
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
      }
    );

    persistToken(data.access_token);
    setState({ token: data.access_token });
    const me = await refreshMe();
    if (!me) {
      logout();
      throw new Error("Failed to refresh user after login.");
    }
    return data;
  } catch (error) {
    if (state.isLoading) {
      setState({ isLoading: false });
    }
    throw error;
  }
};

export const authStore = {
  subscribe: (listener: Listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  getSnapshot: (): AuthSnapshot => ({
    ...state,
    isAuthenticated: Boolean(state.token),
  }),
  getState: () => state,
  login,
  logout,
  refreshMe,
};

const bootstrap = () => {
  if (state.token) {
    void refreshMe();
  } else {
    setState({ isLoading: false });
  }
};

bootstrap();
