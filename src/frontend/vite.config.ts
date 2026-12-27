import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8930",
        changeOrigin: true,
      },
      "/git": {
        target: "http://127.0.0.1:8930",
        changeOrigin: true,
      },
      "/health": {
        target: "http://127.0.0.1:8930",
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
    assetsDir: "static",
    emptyOutDir: true,
  },
  test: {
    environment: "jsdom",
    globals: false,
    setupFiles: "./src/__tests__/setup.ts",
    include: ["src/__tests__/**/*.test.{ts,tsx}"],
  },
});
