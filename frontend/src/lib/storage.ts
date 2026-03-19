export type WebStorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

function resolveLegacyKeys(legacyKeys?: string | string[]): string[] {
  if (!legacyKeys) {
    return [];
  }
  return Array.isArray(legacyKeys) ? legacyKeys : [legacyKeys];
}

export function readStorageWithLegacy(
  storage: WebStorageLike | undefined,
  key: string,
  legacyKeys?: string | string[],
): string | null {
  if (!storage) {
    return null;
  }

  const current = storage.getItem(key);
  if (current !== null) {
    return current;
  }

  for (const legacyKey of resolveLegacyKeys(legacyKeys)) {
    const legacyValue = storage.getItem(legacyKey);
    if (legacyValue === null) {
      continue;
    }
    storage.setItem(key, legacyValue);
    storage.removeItem(legacyKey);
    return legacyValue;
  }

  return null;
}

export function writeStorageAndClearLegacy(
  storage: WebStorageLike | undefined,
  key: string,
  value: string,
  legacyKeys?: string | string[],
): void {
  if (!storage) {
    return;
  }

  storage.setItem(key, value);
  for (const legacyKey of resolveLegacyKeys(legacyKeys)) {
    if (legacyKey !== key) {
      storage.removeItem(legacyKey);
    }
  }
}

export function removeStorageKeys(
  storage: WebStorageLike | undefined,
  keys: string | string[],
): void {
  if (!storage) {
    return;
  }

  for (const key of resolveLegacyKeys(keys)) {
    storage.removeItem(key);
  }
}
