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

const rawBaseUrl = import.meta.env.VITE_API_BASE_URL as string | undefined;
const API_BASE_URL = rawBaseUrl && rawBaseUrl.trim().length > 0
  ? rawBaseUrl.replace(/\/+$/, "")
  : "http://localhost:8000";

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

apiClient.interceptors.request.use((config) => {
  const token = authHandlers.getToken();
  if (token) {
    config.headers = config.headers ?? {};
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  (error: AxiosError) => {
    if (error.response?.status === 401) {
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
