import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
    // The lazy-loaded three.js orb chunk is expectedly large; it's
    // code-split and only fetched when actually rendered, never blocking
    // the main bundle.
    chunkSizeWarningLimit: 1000,
  },
});
