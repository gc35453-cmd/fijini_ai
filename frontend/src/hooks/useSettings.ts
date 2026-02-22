import { useLocalStorageState } from "./useLocalStorage";

export const SETTINGS_KEY = "fijini.settings.v1";

export type SettingsTabId = "general" | "system" | "ml";
export type OddsFormat = "decimal" | "fractional" | "american";
export type HomePage = "dashboard" | "partidos" | "apuestas";
export type Timezone = "America/Argentina/San_Juan" | "UTC" | "America/New_York";

export interface SettingsState {
  compactMode: boolean;
  oddsFormat: OddsFormat;
  homePage: HomePage;
  timezone: Timezone;
  confirmBeforeRegisterBet: boolean;
  showAdvancedTools: boolean;
  activeTab: SettingsTabId;
}

export const DEFAULT_SETTINGS: SettingsState = {
  compactMode: false,
  oddsFormat: "decimal",
  homePage: "dashboard",
  timezone: "America/Argentina/San_Juan",
  confirmBeforeRegisterBet: true,
  showAdvancedTools: false,
  activeTab: "general",
};

export function useSettings() {
  return useLocalStorageState<SettingsState>(SETTINGS_KEY, DEFAULT_SETTINGS, {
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
