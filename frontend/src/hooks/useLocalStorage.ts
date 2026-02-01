import { useEffect, useState } from "react";

type LocalStorageOptions<T> = {
  serialize?: (value: T) => string;
  deserialize?: (value: string) => T;
};

export function useLocalStorageState<T>(
  key: string,
  initialValue: T,
  options: LocalStorageOptions<T> = {},
) {
  const { serialize = JSON.stringify, deserialize = JSON.parse } = options;

  const [state, setState] = useState<T>(() => {
    if (typeof window === "undefined") return initialValue;
    try {
      const stored = window.localStorage.getItem(key);
      if (stored === null) return initialValue;
      return deserialize(stored);
    } catch {
      return initialValue;
    }
  });

  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      window.localStorage.setItem(key, serialize(state));
    } catch {
      // ignore write errors (quota/private mode)
    }
  }, [key, serialize, state]);

  return [state, setState] as const;
}
