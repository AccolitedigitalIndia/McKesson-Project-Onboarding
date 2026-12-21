/** Whether this build shows the Workflow Test Console in the account menu. A non-secret build
 *  switch (`VITE_WF_CONSOLE=true`) that mirrors the server's: the BFF's `WF_RUNNER_UI` and the
 *  runner's `WORKER_CONSOLE_API`. Unset means hidden, so production never offers a link to a
 *  console that answers 404. It is display only: the BFF checks the permission on every call. */
export const wfConsoleEnabled = (): boolean => import.meta.env.VITE_WF_CONSOLE === "true";
