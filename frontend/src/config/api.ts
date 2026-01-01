// src/config/api.ts
import axios from "axios";

const ENV_BASE_URL = import.meta.env.VITE_API_BASE_URL;

export const API_BASE_URL =
  ENV_BASE_URL && ENV_BASE_URL.trim().length > 0
    ? ENV_BASE_URL.replace(/\/+$/, "")
    : "http://localhost:8000";

export const ENDPOINTS = {
  AUTH: {
    LOGIN: "/usuarios/login",
    REGISTER: "/usuarios/registro",
    ME: "/usuarios/me",
  },
  // Aquí más adelante puedes agregar PARTIDOS, ANALISIS, etc.
};

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    "Content-Type": "application/json",
  },
});

// 🔐 Interceptor de REQUEST: añade el token a cada request
apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem("access_token");
  if (token) {
    config.headers = config.headers ?? {};
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// 🔐 Interceptor de RESPONSE: si hay 401, limpia token y redirige a /login
apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem("access_token");
      window.location.href = "/login";
    }
    return Promise.reject(error);
  }
);

export default apiClient;
