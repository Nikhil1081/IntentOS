import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// In development the page talks to the backend through this proxy, which adds the session token.
// The token therefore never reaches browser code. The installed app gets it from the Rust side.
const backend = process.env.INTENTOS_DEV_BACKEND ?? "http://127.0.0.1:8765";
const token = process.env.INTENTOS_TOKEN ?? "";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  clearScreen: false,
  server: { host: "127.0.0.1", port: 1420, strictPort: true, proxy: { "/api": { target: backend, changeOrigin: true, headers: { authorization: `Bearer ${token}` } } } },
  build: { target: "es2022", chunkSizeWarningLimit: 900 },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"] },
});
