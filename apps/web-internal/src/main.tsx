import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "@tanstack/react-router";
import { authProvider } from "./auth";
import { router } from "./router";
import "./index.css";

// Block the first render until any saved session is read, so route guards
// see an accurate isAuthenticated() on a cold page load.
void authProvider.init().then(() => {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <RouterProvider router={router} />
    </StrictMode>,
  );
});
