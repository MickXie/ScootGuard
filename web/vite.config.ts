import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";

// 開發時（npm run dev）把 /api 轉給 platform/web_server.py；正式使用由它直接提供 dist/
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": { target: "http://127.0.0.1:8088", changeOrigin: true, headers: { origin: "http://127.0.0.1:8088" } } } },
  build: { rollupOptions: { input: { index: resolve(__dirname, "index.html"), app: resolve(__dirname, "app.html"), relay: resolve(__dirname, "relay.html"), login: resolve(__dirname, "login.html") } } },
});
