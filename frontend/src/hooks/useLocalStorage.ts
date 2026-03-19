import { useEffect, useState } from "react";
import { readStorageWithLegacy, writeStorageAndClearLegacy } from "../lib/storage";

type LocalStorageOptions<T> = {
  serialize?: (value: T) => string;
  deserialize?: (value: string) => T;
  legacyKeys?: string | string[];
};

export function useLocalStorageState<T>(
  key: string,
  initialValue: T,
  options: LocalStorageOptions<T> = {},
) {
  const { serialize = JSON.stringify, deserialize = JSON.parse, legacyKeys } = options;

  const [state, setState] = useState<T>(() => {
    if (typeof window === "undefined") return initialValue;
    try {
      const stored = readStorageWithLegacy(window.localStorage, key, legacyKeys);
      if (stored === null) return initialValue;
      return deserialize(stored);
    } catch {
      return initialValue;
    }
  });

  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      writeStorageAndClearLegacy(window.localStorage, key, serialize(state), legacyKeys);
    } catch {
      // ignore write errors (quota/private mode)
    }
  }, [key, legacyKeys, serialize, state]);

  return [state, setState] as const;
}
