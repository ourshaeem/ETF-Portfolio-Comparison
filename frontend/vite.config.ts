import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, proxy API + WebSocket calls to the FastAPI service on :8000.
export default defineConfig({
  plugins: [react()],
  build: {
    // One vendor bundle (~550 kB, ~165 kB gzipped). Don't split react / react-dom into
    // separate chunks: circular chunk imports leave React undefined at start-up.
    chunkSizeWarningLimit: 700,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/ws": { target: "ws://localhost:8000", ws: true },
    },
  },
});
