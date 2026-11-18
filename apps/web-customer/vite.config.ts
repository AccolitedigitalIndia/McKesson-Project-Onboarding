import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [
    tailwindcss(), // must precede react()
    react(),
  ],
  server: {
    port: 5173,
    // Same-origin access to bff-customer so the HttpOnly session cookie works.
    proxy: {
      "/auth": "http://localhost:8000",
      "/api": {
        target: "http://localhost:8000",
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
  },
});
