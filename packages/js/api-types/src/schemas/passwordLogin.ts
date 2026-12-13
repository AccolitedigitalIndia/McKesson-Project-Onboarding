import { z } from "zod";

// Dev/QA-only email + password sign-in (ADR-0009). Mirrors the answers of
// `session_login.password_login_router` (status) and the `bff-internal` password-users import.

/** The shortest password the server accepts (`session_login.passwords.MIN_PASSWORD_LENGTH`). */
export const MIN_PASSWORD_LENGTH = 12;

// POST /auth/password/status: `questions` is null unless the address is a user with no password yet.
export const PasswordStatusResponseSchema = z.object({
  exists: z.boolean(),
  password_set: z.boolean(),
  questions: z.tuple([z.string(), z.string()]).nullable(),
});
export type PasswordStatusResponse = z.infer<typeof PasswordStatusResponseSchema>;

export const PasswordImportRowStatusEnum = z.enum(["created", "exists"]);
export type PasswordImportRowStatus = z.infer<typeof PasswordImportRowStatusEnum>;

// POST /api/admin/password-users/import, 200.
export const PasswordUserImportResultSchema = z.object({
  created: z.number().int().nonnegative(),
  exists: z.number().int().nonnegative(),
  rows: z.array(z.object({ line: z.number().int(), status: PasswordImportRowStatusEnum })),
});
export type PasswordUserImportResult = z.infer<typeof PasswordUserImportResultSchema>;

// The same route, 422: a line number (0 is the file as a whole), a column name and a fixed
// sentence, never a value from the file.
export const PasswordUserImportErrorsSchema = z.object({
  errors: z.array(z.object({ line: z.number().int(), column: z.string(), message: z.string() })),
});
export type PasswordUserImportErrors = z.infer<typeof PasswordUserImportErrorsSchema>;
