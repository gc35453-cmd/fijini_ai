import React, { createContext, useContext, useEffect, useState } from "react";
import { readStorageWithLegacy, writeStorageAndClearLegacy } from "../lib/storage";
import {
  LEGACY_SETTINGS_KEYS,
  LEGACY_THEME_KEYS,
  SETTINGS_KEY,
  THEME_KEY,
} from "../lib/storageKeys";

type Theme = "light" | "dark" | "system";

interface ThemeContextValue {
  theme: Theme;
  setTheme: (theme: Theme) => void;
  /** The resolved theme after applying system preference */
  resolvedTheme: "light" | "dark";
}

const ThemeContext = createContext<ThemeContextValue | undefined>(undefined);

function getSystemTheme(): "light" | "dark" {
  if (typeof window === "undefined") return "dark";
  return window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

function readStoredTheme(defaultTheme: Theme): Theme {
  if (typeof window === "undefined") return defaultTheme;

  const stored = readStorageWithLegacy(window.localStorage, THEME_KEY, LEGACY_THEME_KEYS);
  if (stored === "light" || stored === "dark" || stored === "system") {
    return stored;
  }

  // Migrate legacy settings.darkMode -> avenor.theme
  try {
    const legacy = readStorageWithLegacy(window.localStorage, SETTINGS_KEY, LEGACY_SETTINGS_KEYS);
    if (legacy) {
      const parsed = JSON.parse(legacy);
      if (typeof parsed.darkMode === "boolean") {
        const migrated: Theme = parsed.darkMode ? "dark" : "light";
        writeStorageAndClearLegacy(window.localStorage, THEME_KEY, migrated, LEGACY_THEME_KEYS);
        return migrated;
      }
    }
  } catch {
    // Ignore parse errors
  }

  return defaultTheme;
}

function applyTheme(resolved: "light" | "dark") {
  const root = document.documentElement;
  if (resolved === "dark") {
    root.classList.add("dark");
  } else {
    root.classList.remove("dark");
  }
}

interface ThemeProviderProps {
  children: React.ReactNode;
  defaultTheme?: Theme;
}

export const ThemeProvider: React.FC<ThemeProviderProps> = ({
  children,
  defaultTheme = "dark",
}) => {
  const [theme, setThemeState] = useState<Theme>(() =>
    readStoredTheme(defaultTheme),
  );
  const [resolvedTheme, setResolvedTheme] = useState<"light" | "dark">(() => {
    const initial = readStoredTheme(defaultTheme);
    return initial === "system" ? getSystemTheme() : initial;
  });

  const setTheme = (newTheme: Theme) => {
    writeStorageAndClearLegacy(window.localStorage, THEME_KEY, newTheme, LEGACY_THEME_KEYS);
    setThemeState(newTheme);
  };

  // Apply resolved theme to DOM + handle system listener
  useEffect(() => {
    if (theme === "system") {
      const resolved = getSystemTheme();
      setResolvedTheme(resolved);
      applyTheme(resolved);

      const mq = window.matchMedia("(prefers-color-scheme: dark)");
      const handler = (e: MediaQueryListEvent) => {
        const next = e.matches ? "dark" : "light";
        setResolvedTheme(next);
        applyTheme(next);
      };
      mq.addEventListener("change", handler);
      return () => mq.removeEventListener("change", handler);
    }

    // Explicit light or dark
    setResolvedTheme(theme);
    applyTheme(theme);
  }, [theme]);

  return (
    <ThemeContext.Provider value={{ theme, setTheme, resolvedTheme }}>
      {children}
    </ThemeContext.Provider>
  );
};

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error("useTheme must be used within a ThemeProvider");
  }
  return ctx;
}
