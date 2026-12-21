import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [
    tailwindcss(), // must precede react()
    react(),
  ],
  server: {
    port: 5174,
    // bff-internal owns the Okta login and the session cookie. Proxying keeps the
    // cookie same-origin, so no CORS or cross-site cookie settings are needed.
    // Okta redirects to <web origin>/auth/callback, which lands on the BFF here.
    proxy: {
      "/auth": "http://localhost:8001",
      "/api": "http://localhost:8001",
      "/workflow": "http://localhost:8001",
      // The Workflow Test Console (dev and QA): bff-internal proxies it to the workflow runner.
      "/wfr": "http://localhost:8001",
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
  },
});
