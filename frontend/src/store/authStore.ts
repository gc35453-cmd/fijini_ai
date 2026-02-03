import { apiClient, configureApiClient } from "../lib/apiClient";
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
  if (!state.token) {
    setState({ user: null, isLoading: false });
    return null;
  }

  setState({ isLoading: true });
  try {
    const { data } = await apiClient.get<Usuario>("/usuarios/me");
    setState({ user: data, isLoading: false });
    return data;
  } catch (error) {
    setState({ user: null, isLoading: false });
    return null;
  }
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
