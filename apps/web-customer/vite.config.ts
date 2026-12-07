import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig(({ mode }) => {
  // Opt-in dev proxy for pointing the local frontend at a remote backend
  // (e.g. the Azure-hosted BFF) without needing the remote CORS_ORIGINS to
  // allow localhost. Set API_PROXY_TARGET to the backend origin and
  // VITE_API_BASE_URL=/api so the browser only ever talks to the Vite server.
  // Both must be set together. Load from this directory (not process.cwd()) so
  // it works regardless of where Vite is launched from, and only read the
  // prefixes we need.
  const env = loadEnv(mode, __dirname, ["API_PROXY_", "VITE_"]);
  const proxyTarget = env.API_PROXY_TARGET;
  const viaProxy = env.VITE_API_BASE_URL === "/api";

  // TODO: replace console.warn once frontend logging is set up.
  if (proxyTarget && !viaProxy) {
    console.warn(
      "[vite] API_PROXY_TARGET is set but VITE_API_BASE_URL is not '/api'; " +
        "the browser will bypass the dev proxy.",
    );
  } else if (!proxyTarget && viaProxy) {
    console.warn(
      "[vite] VITE_API_BASE_URL is '/api' but API_PROXY_TARGET is not set; " +
        "API requests will not be proxied.",
    );
  }

  const backend = proxyTarget || "http://localhost:8000";
  const backendProxy = {
    target: backend,
    // Only a remote backend needs the Host header changed and the browser's Origin dropped
    // (so its CORS middleware treats proxied calls as server-to-server).
    ...(proxyTarget
      ? {
          changeOrigin: true,
          configure: (proxy: {
            on: (
              event: "proxyReq",
              cb: (req: { removeHeader: (name: string) => void }) => void,
            ) => void;
          }) => {
            proxy.on("proxyReq", (proxyReq) => {
              proxyReq.removeHeader("origin");
            });
          },
        }
      : {}),
  };

  return {
    plugins: [
      tailwindcss(), // must precede react()
      react(),
    ],
    server: {
      port: 5173,
      // Same-origin access to bff-customer so the HttpOnly session cookie works: /auth (login,
      // callback, logout, me) and /api both go to the same backend. That is the local BFF unless
      // API_PROXY_TARGET points at a remote one.
      proxy: {
        "/auth": backendProxy,
        "/api": { ...backendProxy, rewrite: (path: string) => path.replace(/^\/api/, "") },
      },
    },
    test: {
      environment: "jsdom",
      globals: true,
      // Tests run on the app's defaults whatever is in a developer's .env (git-ignored, so CI
      // never has it): gateway sign-in, no Okta org. A test that needs okta_js says so itself
      // (vi.stubEnv, or a mocked WEB_ENV).
      env: {
        VITE_SIGNIN_TRANSPORT: "gateway",
        VITE_OKTA_ISSUER: "",
        VITE_OKTA_CLIENT_ID: "",
      },
    },
  };
});
