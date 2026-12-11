import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The API is served on loopback because the warehouse derives from licensed
// data. The dev server proxies /api to it so the browser only ever talks to
// one origin, which keeps CORS out of the development path.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  preview: { port: 4173, strictPort: true },
  build: { outDir: "dist", sourcemap: false, target: "es2020" },
});
