import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

function allowedHosts() {
  const raw = process.env.FRONTEND_ALLOWED_HOSTS?.trim();
  if (!raw || raw === "*" || raw === "true") return true;
  return raw.split(",").map((host) => host.trim()).filter(Boolean);
}

const proxyTarget = process.env.VITE_PROXY_TARGET || "http://127.0.0.1:8001";
const apiProxy = {
  target: proxyTarget,
  changeOrigin: true,
  timeout: 0,
  proxyTimeout: 0
};

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 5173,
    allowedHosts: allowedHosts(),
    proxy: {
      "/api": apiProxy,
      "/docs": apiProxy,
      "/openapi.json": apiProxy
    }
  },
  preview: {
    host: "0.0.0.0",
    port: 5173,
    allowedHosts: allowedHosts(),
    proxy: {
      "/api": apiProxy,
      "/docs": apiProxy,
      "/openapi.json": apiProxy
    }
  }
});
