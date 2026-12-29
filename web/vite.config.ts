/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Built into Neo's static folder and served by cos/server.py at /v2/, so deploying needs no Node.
export default defineConfig({
  base: "/v2/",
  plugins: [react()],
  build: { outDir: "../cos/static/v2", emptyOutDir: true, assetsDir: "assets" },
  server: { proxy: { "/api": { target: process.env.NEO_API ?? "http://127.0.0.1:8788", changeOrigin: true } } },
  test: { environment: "jsdom", globals: true, setupFiles: ["./src/test-setup.ts"], include: ["src/**/*.test.{ts,tsx}"] },
});
