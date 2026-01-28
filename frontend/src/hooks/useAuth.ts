// src/hooks/useAuth.ts
import { useSyncExternalStore } from "react";
import { authStore } from "../store/authStore";

// React requiere que getSnapshot sea estable.
// Si authStore.getSnapshot crea un objeto nuevo por llamada,
// useSyncExternalStore puede entrar en loop ("getSnapshot should be cached").
let cachedSnapshot = authStore.getSnapshot();

const subscribe = (onStoreChange: () => void) =>
  authStore.subscribe(() => {
    cachedSnapshot = authStore.getSnapshot();
    onStoreChange();
  });

const getSnapshot = () => cachedSnapshot;

export const useAuth = () => {
  const snapshot = useSyncExternalStore(
    subscribe,
    getSnapshot,
    getSnapshot
  );

  return {
    ...snapshot,
    login: authStore.login,
    logout: authStore.logout,
    refreshMe: authStore.refreshMe,
  };
};
