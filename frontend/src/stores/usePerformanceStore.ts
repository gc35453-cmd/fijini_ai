import { create } from "zustand";
import { papertradePerformance, type PapertradePerformanceResponse } from "../api/papertrade";

interface PerformanceState {
  metrics: PapertradePerformanceResponse | null;
  isLoading: boolean;
  error: string | null;
  lastFetched: number;
  fetchMetrics: (marketId?: number) => Promise<void>;
}

export const usePerformanceStore = create<PerformanceState>((set, get) => ({
  metrics: null,
  isLoading: false,
  error: null,
  lastFetched: 0,

  fetchMetrics: async (marketId?: number) => {
    // Debounce: don't refetch within 60s
    const now = Date.now();
    if (now - get().lastFetched < 60_000 && get().metrics !== null) return;

    set({ isLoading: true, error: null });
    try {
      const data = await papertradePerformance(marketId);
      set({ metrics: data, isLoading: false, lastFetched: Date.now() });
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Unknown error", isLoading: false });
    }
  },
}));
