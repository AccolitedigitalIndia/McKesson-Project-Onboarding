/**
 * Dev/QA-only email + password sign-in (ADR-0009), three same-origin POSTs:
 *
 *  - /auth/password/status        is the address a user here, has it a password yet (and its two
 *                              questions if not)
 *  - /auth/password/set-password  the first-time choice of a password (date of birth + two answers)
 *  - /auth/password/login         the sign-in; 204 plus the same HttpOnly session cookie as Okta's
 *
 * The browser never sees a token. A refusal is a value, not text from the server: only the support
 * reference of a 401 and the "role being set up" answer are kept.
 */

import { API_PATHS, PasswordStatusResponseSchema, supportReferenceOf } from "@mckesson/api-types";
import { useMutation } from "@tanstack/react-query";

export type PasswordLoginResult =
  | { ok: true }
  | { ok: false; status: number; reference?: string; rolePending: boolean };

export type PasswordStatus = { exists: boolean; passwordSet: boolean; questions: [string, string] };

export type SetPasswordResult =
  | { ok: true }
  | { ok: false; status: number; reference?: string; passwordRules: boolean };

async function post(path: string, body: unknown): Promise<Response> {
  return fetch(path, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null; // No JSON body: the status alone says what happened.
  }
}

// `detail` of a refusal (`role_pending`, `password_rules`): only ever compared, never shown.
function detailOf(body: unknown): unknown {
  return (body as { detail?: unknown } | null)?.detail;
}

export async function postPasswordLogin(
  email: string,
  password: string,
): Promise<PasswordLoginResult> {
  const response = await post(API_PATHS.authPasswordLogin, { email, password });
  if (response.ok) return { ok: true };
  const body = await readJson(response);
  return {
    ok: false,
    status: response.status,
    reference: supportReferenceOf(body),
    rolePending: response.status === 403 && detailOf(body) === "role_pending",
  };
}

/**
 * `null` only for 404 (not enabled here). Any other refusal (429, 5xx) throws, so the page shows
 * the generic "failed" copy, as it does for a network error.
 */
export async function postPasswordStatus(email: string): Promise<PasswordStatus | null> {
  const response = await post(API_PATHS.authPasswordStatus, { email });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`password status failed: ${response.status}`);
  // A shape the page does not expect is a failure, never "no password yet".
  const parsed = PasswordStatusResponseSchema.safeParse(await readJson(response));
  if (!parsed.success) throw new Error("password status failed: unexpected response");
  const { exists, password_set: passwordSet, questions } = parsed.data;
  return { exists, passwordSet, questions: questions ?? ["", ""] };
}

export async function postChoosePassword(input: {
  email: string;
  dob: string;
  answer1: string;
  answer2: string;
  password: string;
}): Promise<SetPasswordResult> {
  const response = await post(API_PATHS.authChoosePassword, {
    email: input.email,
    dob: input.dob,
    answer_1: input.answer1,
    answer_2: input.answer2,
    password: input.password,
  });
  if (response.ok) return { ok: true };
  const body = await readJson(response);
  return {
    ok: false,
    status: response.status,
    reference: supportReferenceOf(body),
    passwordRules: response.status === 422 && detailOf(body) === "password_rules",
  };
}

// Passwords and answers live only in the form's state: `reset()` after every attempt detaches them,
// and gcTime: 0 drops them from the mutation cache as soon as nothing observes the mutation (the
// default keeps them for minutes).
export function usePasswordLogin() {
  return useMutation({
    gcTime: 0,
    mutationFn: ({ email, password }: { email: string; password: string }) =>
      postPasswordLogin(email, password),
  });
}

export function usePasswordStatus() {
  return useMutation({
    gcTime: 0,
    mutationFn: ({ email }: { email: string }) => postPasswordStatus(email),
  });
}

export function useChoosePassword() {
  return useMutation({
    gcTime: 0,
    mutationFn: (input: Parameters<typeof postChoosePassword>[0]) => postChoosePassword(input),
  });
}
