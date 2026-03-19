import { create } from "zustand";
import { pipelineGetObservability, type PipelineObservabilityResponse } from "../api/pipeline";

interface SystemState {
  pipeline: PipelineObservabilityResponse | null;
  isLoading: boolean;
  error: string | null;
  lastFetched: number;
  fetchPipelineStatus: () => Promise<void>;
}

export const useSystemStore = create<SystemState>((set, get) => ({
  pipeline: null,
  isLoading: false,
  error: null,
  lastFetched: 0,

  fetchPipelineStatus: async () => {
    // Debounce: don't refetch within 30s
    const now = Date.now();
    if (now - get().lastFetched < 30_000 && get().pipeline !== null) return;

    set({ isLoading: true, error: null });
    try {
      const data = await pipelineGetObservability();
      set({ pipeline: data, isLoading: false, lastFetched: Date.now() });
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Unknown error", isLoading: false });
    }
  },
}));
