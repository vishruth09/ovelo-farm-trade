import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The dev server proxies /api to FastAPI so the browser talks to one origin (no CORS needed in development).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Listen on all network interfaces so a phone on the same Wi-Fi can open http://<PC-IP>:5173.
    // Only the dev server is exposed; /api is proxied to FastAPI on this machine.
    host: true,
    proxy: { "/api": { target: process.env.VITE_API_PROXY || "http://localhost:8000", changeOrigin: true } },
  },
  build: { sourcemap: false, chunkSizeWarningLimit: 800 },
});
