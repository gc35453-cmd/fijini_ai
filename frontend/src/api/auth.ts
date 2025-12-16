// src/api/auth.ts
import apiClient, { ENDPOINTS } from "../config/api";
import { TokenResponse, Usuario } from "../types";

export const authApi = {
  login: async (username: string, password: string): Promise<TokenResponse> => {
    // FastAPI OAuth2 espera form-urlencoded
    const params = new URLSearchParams();
    params.append("username", username);
    params.append("password", password);

    const { data } = await apiClient.post<TokenResponse>(
      ENDPOINTS.AUTH.LOGIN,
      params,
      {
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
      }
    );
    return data;
  },

  register: async (email: string, password: string) => {
    const { data } = await apiClient.post(ENDPOINTS.AUTH.REGISTER, {
      email,
      password,
    });
    return data;
  },

  me: async (): Promise<Usuario> => {
    const { data } = await apiClient.get<Usuario>(ENDPOINTS.AUTH.ME);
    return data;
  },
};
