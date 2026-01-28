// src/api/auth.ts
import apiClient from "../lib/apiClient";
import { TokenResponse, Usuario } from "../types";

export const authApi = {
  login: async (username: string, password: string): Promise<TokenResponse> => {
    // FastAPI OAuth2 espera form-urlencoded
    const params = new URLSearchParams();
    params.append("username", username);
    params.append("password", password);

    const { data } = await apiClient.post<TokenResponse>(
      "/usuarios/login",
      params,
      {
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
      }
    );
    return data;
  },

  register: async (email: string, password: string) => {
    const { data } = await apiClient.post("/usuarios/registro", {
      email,
      password,
    });
    return data;
  },

  me: async (): Promise<Usuario> => {
    const { data } = await apiClient.get<Usuario>("/usuarios/me");
    return data;
  },
};
