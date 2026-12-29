import { defineConfig } from "@playwright/test";

// Runs the built app (vite preview) with every /api call stubbed: no real Neo data is touched.
export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  fullyParallel: true,
  workers: 4,
  use: { actionTimeout: 5_000, baseURL: "http://localhost:4317/v2/", channel: "chrome", headless: true },
  webServer: { command: "npx vite build --outDir dist-e2e --emptyOutDir && npx vite preview --outDir dist-e2e --port 4317 --strictPort", url: "http://localhost:4317/v2/", reuseExistingServer: false, timeout: 60_000 },
});
