import { defineConfig, searchForWorkspaceRoot } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` proxies the API to the backend on :8000.
// `npm run build` writes the app into backend/dtect/web/, which the backend serves
// (so the Raspberry Pi needs only Python, not Node).
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../backend/dtect/web", emptyOutDir: true },
  server: {
    port: 5173,
    fs: { allow: [searchForWorkspaceRoot("."), "../config/settings.example.json"] },
    proxy: {
      "/api": { target: "http://localhost:8000", xfwd: true },
      "/ws": { target: "ws://localhost:8000", ws: true, xfwd: true },
    },
  },
});
