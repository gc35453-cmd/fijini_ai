import axios, { AxiosError, AxiosInstance } from "axios";

type AuthHandlers = {
  getToken: () => string | null;
  onAuthError: () => void;
};

export class ApiError extends Error {
  status: number | null;
  data: unknown;
  code: string | undefined;

  constructor(message: string, status: number | null, data: unknown, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.data = data;
    this.code = code;
  }
}

type BrowserLocationLike = Pick<Location, "hostname" | "origin" | "protocol">;

export const resolveApiBaseUrl = (
  rawBaseUrl: string | undefined,
  location?: BrowserLocationLike,
): string => {
  const trimmed = rawBaseUrl?.trim();
  if (trimmed) {
    return trimmed.replace(/\/+$/, "");
  }

  if (location) {
    const hostname = location.hostname.trim().toLowerCase();
    if (hostname === "localhost" || hostname === "127.0.0.1" || hostname === "::1") {
      return `${location.protocol}//${location.hostname}:8000`;
    }
    return location.origin.replace(/\/+$/, "");
  }

  return "http://localhost:8000";
};

const rawBaseUrl = (
  import.meta as ImportMeta & {
    env?: Record<string, string | undefined>;
  }
).env?.VITE_API_URL ?? (
  import.meta as ImportMeta & {
    env?: Record<string, string | undefined>;
  }
).env?.VITE_API_BASE_URL;
const API_BASE_URL = resolveApiBaseUrl(
  rawBaseUrl,
  typeof window !== "undefined" ? window.location : undefined,
);

let authHandlers: AuthHandlers = {
  getToken: () => null,
  onAuthError: () => {},
};

export const configureApiClient = (handlers: AuthHandlers) => {
  authHandlers = handlers;
};

export const apiClient: AxiosInstance = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    "Content-Type": "application/json",
  },
});

// Endpoints públicos: no deben llevar Authorization aunque haya token.
const NO_AUTH_PATHS = new Set<string>([
  "/usuarios/login",
  "/usuarios/registro",
]);

const shouldAttachAuth = (url?: string): boolean => {
  if (!url) return true;
  const path = (url.startsWith("/") ? url : `/${url}`).split("?")[0];
  return !NO_AUTH_PATHS.has(path);
};

apiClient.interceptors.request.use((config) => {
  // Si es endpoint público, asegurar que NO se envíe Authorization.
  if (!shouldAttachAuth(config.url)) {
    config.headers = config.headers ?? {};
    if ((config.headers as any).Authorization) {
      delete (config.headers as any).Authorization;
    }
    return config;
  }

  const token = authHandlers.getToken();
  if (token) {
    config.headers = config.headers ?? {};
    if (!(config.headers as any).Authorization) {
      (config.headers as any).Authorization = `Bearer ${token}`;
    }
  }
  return config;
});


apiClient.interceptors.response.use(
  (response) => response,
  (error: AxiosError) => {
    if (error.response?.status === 401 && shouldAttachAuth(error.config?.url)) {
      authHandlers.onAuthError();
    }
    if (axios.isAxiosError(error)) {
      const status = error.response?.status ?? null;
      const apiError = new ApiError(
        error.message,
        status,
        error.response?.data,
        error.code
      );
      return Promise.reject(apiError);
    }
    return Promise.reject(error);
  }
);

export { API_BASE_URL };

export default apiClient;
