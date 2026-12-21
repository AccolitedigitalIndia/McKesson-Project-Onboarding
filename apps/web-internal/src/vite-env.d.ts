/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "true" in dev and QA builds: shows the Workflow Test Console menu entry (see lib/consoleFlag.ts). */
  readonly VITE_WF_CONSOLE?: string;
}
