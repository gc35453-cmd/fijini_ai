// src/hooks/useAuth.ts
import { useSyncExternalStore } from "react";
import { authStore } from "../store/authStore";

export const useAuth = () => {
  const snapshot = useSyncExternalStore(
    authStore.subscribe,
    authStore.getSnapshot,
    authStore.getSnapshot
  );

  return {
    ...snapshot,
    login: authStore.login,
    logout: authStore.logout,
    refreshMe: authStore.refreshMe,
  };
};
