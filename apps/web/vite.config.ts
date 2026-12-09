import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "node:path";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "src"),
      // 双端共享层（TECH §9）：源码直连，避免为两个纯 TS 包额外引入构建产物
      "@nova/api-client": path.resolve(__dirname, "../../packages/api-client/src"),
      "@nova/shared": path.resolve(__dirname, "../../packages/shared/src"),
    },
  },
  server: {
    port: 5173,
    fs: { allow: [path.resolve(__dirname, "../..")] },
    proxy: {
      // 本地无 nginx（docker compose 才有），dev 直连 uvicorn :8000
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/ws": { target: "ws://127.0.0.1:8000", ws: true },
    },
  },
  build: { outDir: "dist", sourcemap: false },
});
