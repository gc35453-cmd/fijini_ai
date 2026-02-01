import { useLocalStorageState } from "./useLocalStorage";

export const SETTINGS_KEY = "fijini.settings.v1";

export type SettingsTabId = "general" | "system" | "ml";
export type OddsFormat = "decimal" | "fractional" | "american";
export type HomePage = "dashboard" | "partidos" | "apuestas";
export type Timezone = "America/Argentina/San_Juan" | "UTC" | "America/New_York";

export interface SettingsState {
  darkMode: boolean;
  compactMode: boolean;
  oddsFormat: OddsFormat;
  homePage: HomePage;
  timezone: Timezone;
  confirmBeforeRegisterBet: boolean;
  activeTab: SettingsTabId;
}

export const DEFAULT_SETTINGS: SettingsState = {
  darkMode: true,
  compactMode: false,
  oddsFormat: "decimal",
  homePage: "dashboard",
  timezone: "America/Argentina/San_Juan",
  confirmBeforeRegisterBet: true,
  activeTab: "general",
};

export function useSettings() {
  return useLocalStorageState<SettingsState>(SETTINGS_KEY, DEFAULT_SETTINGS);
}
