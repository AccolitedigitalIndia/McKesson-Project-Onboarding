import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig(({ mode }) => {
  // Opt-in dev proxy for pointing the local frontend at a remote backend
  // (e.g. the Azure-hosted BFF) without needing the remote CORS_ORIGINS to
  // allow localhost. Set API_PROXY_TARGET to the backend origin and
  // VITE_API_BASE_URL=/api so the browser only ever talks to the Vite server.
  const env = loadEnv(mode, process.cwd(), "");
  const proxyTarget = env.API_PROXY_TARGET;

  return {
    plugins: [
      tailwindcss(), // must precede react()
      react(),
    ],
    server: {
      port: 5173,
      proxy: proxyTarget
        ? {
            "/api": {
              target: proxyTarget,
              changeOrigin: true,
              rewrite: (path) => path.replace(/^\/api/, ""),
              configure: (proxy) => {
                // Drop the browser's Origin so the remote CORS middleware
                // treats proxied calls as server-to-server.
                proxy.on("proxyReq", (proxyReq) => {
                  proxyReq.removeHeader("origin");
                });
              },
            },
          }
        : undefined,
    },
    test: {
      environment: "jsdom",
      globals: true,
    },
  };
});
