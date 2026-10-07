import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

function App() {
  return <div>web-internal scaffold — no pages yet</div>;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
