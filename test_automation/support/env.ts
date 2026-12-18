import { readFileSync } from "node:fs";
import tls from "node:tls";
import { fileURLToPath } from "node:url";

// Also trust the operating system's certificate store. On machines behind a
// TLS-inspecting corporate proxy, Node's bundled CA list alone rejects every
// external HTTPS call (UNABLE_TO_GET_ISSUER_CERT_LOCALLY), e.g. to
// Microsoft Graph. Needs Node 22.19+; older Node keeps its default list.
function trustSystemCertificates(): void {
  const t = tls as typeof tls & {
    getCACertificates?: (type: "default" | "system") => string[];
    setDefaultCACertificates?: (certs: string[]) => void;
  };
  if (!t.getCACertificates || !t.setDefaultCACertificates) return;
  try {
    t.setDefaultCACertificates([
      ...t.getCACertificates("default"),
      ...t.getCACertificates("system"),
    ]);
  } catch {
    // keep Node's default list
  }
}

trustSystemCertificates();

// Loads test_automation/.env (git-ignored) into process.env, so local secrets
// (OKTA_ADMIN_API_TOKEN, E2E_INVITATION_API_KEY, ...) need not be set in every
// shell. A variable already set in the environment wins over the file.
// Imported for its side effect by the support modules that read process.env.
// See .env.example for the variables.

function loadDotenv(): void {
  let text: string;
  try {
    text = readFileSync(fileURLToPath(new URL("../.env", import.meta.url)), "utf8");
  } catch {
    return; // no .env: rely on the environment
  }
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const eq = line.indexOf("=");
    if (eq <= 0) continue;
    const key = line.slice(0, eq).trim();
    const value = line
      .slice(eq + 1)
      .trim()
      .replace(/^(["'])(.*)\1$/, "$2");
    if (process.env[key] === undefined && value !== "") process.env[key] = value;
  }
}

loadDotenv();
