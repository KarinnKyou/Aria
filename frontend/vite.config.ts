import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const backend = "http://127.0.0.1:8420";
const proxyPaths = [
  "/events",
  "/state",
  "/turn",
  "/tasks",
  "/history",
  "/timeline",
  "/audio",
  "/utterance",
  "/memories",
  "/probe",
  "/client",
  "/admin",
  "/health",
];

export default defineConfig({
  base: "/console/",
  plugins: [react()],
  build: {
    outDir: "../src/web/console",
    emptyOutDir: true,
    sourcemap: false,
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: Object.fromEntries(
      proxyPaths.map((path) => [
        path,
        { target: backend, changeOrigin: false, ws: false },
      ]),
    ),
  },
});
