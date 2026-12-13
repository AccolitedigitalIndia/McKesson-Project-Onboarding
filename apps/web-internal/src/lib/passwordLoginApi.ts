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

import { API_PATHS } from "@mckesson/api-types";
import { useMutation } from "@tanstack/react-query";

export type PasswordLoginResult =
  | { ok: true }
  | { ok: false; status: number; reference?: string; rolePending: boolean };

export type PasswordStatus = { exists: boolean; passwordSet: boolean; questions: [string, string] };

export type SetPasswordResult =
  | { ok: true }
  | { ok: false; status: number; reference?: string; passwordRules: boolean };

// Only a well-formed reference is kept, so a response cannot put text on the page.
const REFERENCE = /^[A-Z]{2,10}-[A-Z]{2,10}-\d{5}$/;

async function post(path: string, body: unknown): Promise<Response> {
  return fetch(path, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

async function readJson(response: Response): Promise<Record<string, unknown>> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object") return body as Record<string, unknown>;
  } catch {
    // No JSON body: the status alone says what happened.
  }
  return {};
}

function referenceOf(body: Record<string, unknown>): string | undefined {
  const ref = body.reference;
  return typeof ref === "string" && REFERENCE.test(ref) ? ref : undefined;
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
    reference: referenceOf(body),
    rolePending: response.status === 403 && body.detail === "role_pending",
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
  const body = await readJson(response);
  const q = body.questions;
  const questions: [string, string] =
    Array.isArray(q) && q.length === 2 && q.every((x) => typeof x === "string")
      ? [String(q[0]).slice(0, 300), String(q[1]).slice(0, 300)]
      : ["", ""];
  return { exists: body.exists === true, passwordSet: body.password_set === true, questions };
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
    reference: referenceOf(body),
    passwordRules: response.status === 422 && body.detail === "password_rules",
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
