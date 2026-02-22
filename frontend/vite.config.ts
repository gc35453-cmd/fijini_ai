// vite.config.ts
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return;

          if (id.includes("react-dom") || id.includes("/react/")) return "react-vendor";
          if (id.includes("react-router")) return "router-vendor";
          if (id.includes("recharts") || id.includes("/d3-")) return "charting-vendor";
          if (id.includes("lucide-react") || id.includes("clsx") || id.includes("tailwind-merge")) return "ui-vendor";
          if (id.includes("axios")) return "http-vendor";
        },
      },
    },
  },
});
