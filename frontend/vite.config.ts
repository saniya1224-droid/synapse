import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const proxy = { "/api": "http://127.0.0.1:8104" };

export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: 5104, strictPort: true, proxy },
  preview: { host: "127.0.0.1", port: 5104, strictPort: true, proxy },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"] },
});
