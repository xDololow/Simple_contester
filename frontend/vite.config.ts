import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

function allowedHosts() {
  const raw = process.env.FRONTEND_ALLOWED_HOSTS?.trim();
  if (!raw || raw === "*" || raw === "true") return true;
  return raw.split(",").map((host) => host.trim()).filter(Boolean);
}

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 5173,
    allowedHosts: allowedHosts()
  }
});
