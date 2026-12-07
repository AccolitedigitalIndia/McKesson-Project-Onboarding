import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { authProvider } from "./auth";
import { queryClient } from "./lib/queryClient";
import { router } from "./router";
import "./index.css";

// Block the first render until any saved session is read, so route guards
// see an accurate isAuthenticated() on a cold page load.
void authProvider.init().then(() => {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </StrictMode>,
  );
});
