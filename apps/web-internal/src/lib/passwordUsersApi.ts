/**
 * Dev/QA-only user import (ADR-0009): POST /api/admin/password-users/import with the CSV as the body.
 *
 * Administrators only; the route does not exist outside dev and QA (404). The server checks the
 * whole file and creates nobody if anything is wrong, answering 422 with a list of problems (a
 * line number, a column name and a fixed sentence: never a value from the file).
 */

import {
  API_PATHS,
  PasswordUserImportErrorsSchema,
  PasswordUserImportResultSchema,
  type PasswordImportRowStatus,
} from "@mckesson/api-types";
import { useMutation } from "@tanstack/react-query";

export const MAX_IMPORT_BYTES = 256 * 1024;

export type ImportProblem = { line: number; column: string; message: string };
export type ImportRowStatus = PasswordImportRowStatus;

export type ImportResult =
  | { ok: true; created: number; exists: number; rows: { line: number; status: ImportRowStatus }[] }
  | { ok: false; status: number; problems: ImportProblem[] };

// A 422 whose body is not the expected list of problems yields none, so the page says "failed".
function problemsOf(body: unknown): ImportProblem[] {
  const parsed = PasswordUserImportErrorsSchema.safeParse(body);
  return parsed.success ? parsed.data.errors.slice(0, 200) : [];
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
    // A 200 in a shape the page does not expect is a failure, not an import of nothing.
    const parsed = PasswordUserImportResultSchema.safeParse(body);
    if (!parsed.success) throw new Error("user import failed: unexpected response");
    return { ok: true, ...parsed.data };
  }
  return { ok: false, status: response.status, problems: problemsOf(body) };
}

// The file holds dates of birth and answers: `gcTime: 0` drops it from the mutation cache as soon
// as nothing observes the mutation, and the page resets the mutation after every attempt.
export function useUserImport() {
  return useMutation({ gcTime: 0, mutationFn: (csv: string) => postUserImport(csv) });
}
