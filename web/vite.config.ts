import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` serves the UI on :5173 and forwards the API to the bot's web server.
const backend = process.env.YOBOT_BACKEND ?? "http://127.0.0.1:8080";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": { target: backend, ws: true },
      "/auth": { target: backend },
    },
  },
  build: { outDir: "dist", emptyOutDir: true },
});
