/**
 * Dev/QA-only user import (ADR-0009): POST /api/admin/password-users/import with the CSV as the body.
 *
 * Administrators only; the route does not exist outside dev and QA (404). The server checks the
 * whole file and creates nobody if anything is wrong, answering 422 with a list of problems (a
 * line number, a column name and a fixed sentence: never a value from the file).
 */

import { API_PATHS } from "@mckesson/api-types";
import { useMutation } from "@tanstack/react-query";

export const MAX_IMPORT_BYTES = 256 * 1024;

export type ImportProblem = { line: number; column: string; message: string };
export type ImportRowStatus = "created" | "exists";

export type ImportResult =
  | { ok: true; created: number; exists: number; rows: { line: number; status: ImportRowStatus }[] }
  | { ok: false; status: number; problems: ImportProblem[] };

function problemsOf(body: unknown): ImportProblem[] {
  const list = (body as { errors?: unknown } | null)?.errors;
  if (!Array.isArray(list)) return [];
  return list.slice(0, 200).flatMap((item) => {
    const { line, column, message } = (item ?? {}) as Record<string, unknown>;
    if (typeof line !== "number" || typeof message !== "string") return [];
    return [
      {
        line,
        column: typeof column === "string" ? column.slice(0, 40) : "",
        message: message.slice(0, 200),
      },
    ];
  });
}

export async function postUserImport(csv: string): Promise<ImportResult> {
  const response = await fetch(API_PATHS.adminPasswordUsersImport, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "text/csv" },
    body: csv,
  });
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // No JSON body: the status alone says what happened.
  }
  if (response.ok) {
    const data = (body ?? {}) as Record<string, unknown>;
    const rows = Array.isArray(data.rows)
      ? data.rows.flatMap((r) => {
          const { line, status } = (r ?? {}) as Record<string, unknown>;
          return typeof line === "number" && (status === "created" || status === "exists")
            ? [{ line, status: status as ImportRowStatus }]
            : [];
        })
      : [];
    return {
      ok: true,
      created: typeof data.created === "number" ? data.created : 0,
      exists: typeof data.exists === "number" ? data.exists : 0,
      rows,
    };
  }
  return { ok: false, status: response.status, problems: problemsOf(body) };
}

// The file holds dates of birth and answers: `gcTime: 0` drops it from the mutation cache as soon
// as nothing observes the mutation, and the page resets the mutation after every attempt.
export function useUserImport() {
  return useMutation({ gcTime: 0, mutationFn: (csv: string) => postUserImport(csv) });
}
