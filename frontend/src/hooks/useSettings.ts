import { useLocalStorageState } from "./useLocalStorage";
import { LEGACY_SETTINGS_KEYS, SETTINGS_KEY } from "../lib/storageKeys";

export type SettingsTabId = "general" | "system";
export type OddsFormat = "decimal" | "fractional" | "american";
export type HomePage = "dashboard" | "picks" | "partidos" | "apuestas";
export type Timezone = "America/Argentina/San_Juan" | "UTC" | "America/New_York";

export interface SettingsState {
  compactMode: boolean;
  oddsFormat: OddsFormat;
  homePage: HomePage;
  timezone: Timezone;
  confirmBeforeRegisterBet: boolean;
  activeTab: SettingsTabId;
}

export const DEFAULT_SETTINGS: SettingsState = {
  compactMode: false,
  oddsFormat: "decimal",
  homePage: "dashboard",
  timezone: "America/Argentina/San_Juan",
  confirmBeforeRegisterBet: true,
  activeTab: "general",
};

export function useSettings() {
  return useLocalStorageState<SettingsState>(SETTINGS_KEY, DEFAULT_SETTINGS, {
    legacyKeys: LEGACY_SETTINGS_KEYS,
    deserialize: (value: string) => {
      try {
        const parsed = JSON.parse(value) as Partial<SettingsState>;
        return { ...DEFAULT_SETTINGS, ...parsed };
      } catch {
        return DEFAULT_SETTINGS;
      }
    },
  });
}
