# New Customer Sign-up and MFA Setup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A newly invited customer opens the link from the invitation email, lands on our own screens, chooses a password or a passkey, finishes setting up their sign-in (email code as the MFA for the password path), and ends signed in, with every step done in Okta through okta-auth-js.

**Architecture:** Same as the sign-in work: React runs okta-auth-js (Interaction Code, step mode) and `oktaIdxTransport.ts` maps each Okta state to the existing `SigninStepResponse`, so the activation screens in `apps/web-customer/src/routes/activate.tsx` stay as they are. The backend gets an activation twin of `/auth/signin/okta/start` (no email is known when only a token is in the link) and reuses `/auth/signin/okta/complete` to redeem the interaction code and create the session. Okta enforces the password rules, stores the credentials, and sends the email code.

**Tech Stack:** `@okta/okta-auth-js` 8.0.1 (`idx.start({ activationToken })`, `OktaAuth.webauthn.buildCredentialCreationOptions` / `getAttestation`), React 19, TanStack Query/Router, Vitest, FastAPI, pytest.

**Spec:** The flow the user described, below, plus `docs/superpowers/plans/2026-11-26-customer-signin-okta-auth-js.md`, `docs/superpowers/plans/2026-11-26-okta-auth-js-remaining-work.md` (its Task 6 is replaced by this plan) and `docs/superpowers/spikes/2026-11-okta-auth-js-spike.md`.

The user's flow (screens already exist):
- Choose a sign-in method: password or passkey.
- **Passkey chosen:** create a passkey, register it with Okta, then yes (account ready) or no (back to the choice with the passkey marked unavailable).
- **Password chosen:** create a password; if the rules are met, check them and save the password in Okta; then set up MFA, for now a 6-digit emailed code.

## Global Constraints

- Staff sign-in must not change: no edits to `apps/bff-internal`, `/auth/login`, `/auth/callback`, or the staff handoff in `signin/router.py:identify`.
- TanStack Query for server state; no raw `fetch` in components (calls live in `apps/web-customer/src/services/`); no `console.*` or frontend logger.
- Zod schemas in `packages/js/api-types/src/schemas/`, Pydantic v2 in `packages/python/schemas/src/shared_api/`, kept in sync in one commit; API paths in `packages/js/api-types/src/api.ts`; never hardcode strings that exist in shared schemas.
- All TypeScript strict. Python 3.11+, ruff. Backend logging per ADR-0005: no secrets, codes, tokens, emails or PII in logs.
- Passwords, codes and passkey data are never stored or logged; the browser never requests tokens (`exchangeCodeForTokens: false` on every IDX call); the activation token never stays in the address bar (the screen already strips it).
- Tests use synthetic values only: no real Okta ids, state handles, emails or user data in any test, doc or commit.
- Every Okta-specific string (remediation names, authenticator keys, method types, message keys) lives in the SPIKE-DEPENDENT constants block at the top of `apps/web-customer/src/services/signin/idxStepMapper.ts`.
- Anything unrecognised ends on the failed screen (fail closed); a thrown error is never an unhandled rejection.
- Per ADR-0006 a sign-in never activates an account: the `invited` to `active` change comes only from the Okta event hook.
- Default (`gateway`) behaviour and the mock-gateway tests stay unchanged. Both flags stay off outside local dev.

## Decisions and Okta setup needed before the marked tasks

1. **Enrollment policy (before Task 2, Okta admin):** the current policy has Email and Password as Required, so a passkey-only user cannot finish activation. For both paths the policy needs Email required, Password optional, Passkey optional. Okta then has to be shown to accept either one as the sign-in method (spike S8).
2. **Boundary with flow 3a (invitation and verification) and the email code:** the design has two flows. 3a (not built, out of this plan): the specialist launches onboarding, our invitation service creates the Okta identity and Okta sends the invitation email (link valid 7 days); link valid? (expired -> 2.5 new invitation); existing McKesson account? (-> 2.2b, flow 5a); Verify Your Email with a 6-digit code (2.2, 2.3 wrong code, 2.4 locked). This plan is flow 3b (set up sign-in and MFA), which starts once the email is verified. The seam is the invitation link: its activation token starts the Okta activation, so Task 2 only maps whatever Okta forces before the method choice (including the emailed verification code, because Email is a required authenticator) onto the existing `verify_email` screens. It does NOT build 3a's decisions (existing-account check, new-invitation request, lock handling). If Okta asks for no code before the method choice, 3b starts directly at `choose_method`. Task 0 shows which.
3. **Customer name on the screens:** the old route returned it from the invitation record. Okta does not know it. This plan leaves it out (the screens show generic text). Decide whether to add a backend lookup later.
4. **Passkey cannot be tested on `localhost`:** Okta's RP ID is its own domain. Task 4 is built from the SDK and unit-tested, and its live test waits for a domain (separate decision). The password path is fully testable now.
5. **Email link:** the Okta "User Activation" email template must link to `<our app>/activate?token=${activationToken}` (docs/okta-email-templates/ has the intended template). An Okta admin changes it.

## Review Focus

1. **Used or expired invitation link:** the existing expired-invitation screen, not the failed screen. -> Task 2 test `used_activation_token_maps_to_invitation_expired`.
2. **The account is already active (link opened again):** the existing "you already have an account" screen. -> Task 2 test `already_active_account_maps_to_existing_account`.
3. **Okta rejects the password (policy) or the email code is wrong, expired or resent:** the same screen with an inline error and no lost progress. -> Task 3 tests `okta_policy_rejection_keeps_create_password_with_error`, `wrong_email_code_keeps_enroll_mfa_with_error`, `expired_email_code_can_be_resent`.
4. **A browser or device that cannot create a passkey, or Okta rejects the passkey:** back to the method choice with the passkey marked unavailable, password still works. -> Task 4 test `passkey_rejected_returns_choose_method_with_passkey_failed`.
5. **A passkey-only activation never fires the password event:** the invited user still becomes `active`. -> Task 5 test `passkey_completion_event_activates_invited_user`.

---

## File Structure

| File | Responsibility |
|---|---|
| `docs/superpowers/spikes/2026-11-okta-auth-js-spike.md` (modify) | Live activation findings (S8 flow, S9 events) |
| `apps/bff-customer/src/app/signin/okta_js_router.py` (modify), `transactions.py` (modify) | Activation start and completion of an attempt with no known email |
| `packages/python/schemas/.../schemas.py`, `packages/js/api-types/src/{api.ts,schemas/signin.ts}` (modify) | Shared contract for the activation start |
| `apps/web-customer/src/services/signin/idxStepMapper.ts` (modify) | Pure map of Okta enrollment states to existing steps |
| `apps/web-customer/src/services/signin/oktaIdxTransport.ts` (modify) | Activation adapter functions |
| `apps/web-customer/src/services/signinTransport.ts`, `routes/activate.tsx` (modify) | Switch exports and screen imports |
| `apps/bff-customer/src/app/routes/okta_events.py` (modify) | Which Okta events mark an invitation as completed |

---

### Task 0: Okta setup and a live activation run (human plus one agent)

**Files:**
- Modify: `docs/superpowers/spikes/2026-11-okta-auth-js-spike.md`
- Modify (only if the live run shows different values): `apps/web-customer/src/services/signin/idxStepMapper.ts` constants

**Interfaces:**
- Produces: S8, the remediation order Okta returns for an activation link (with and without a passkey), the real message keys for a rejected password, and S9, the event types Okta sends when an invitee finishes with a password and with a passkey.

- [ ] **Step 1: Okta admin changes.** Enrollment policy per Decision 1; the User Activation template per Decision 5; the event hook (already registered) subscribed to the events recorded in S9. Record what was changed.
- [ ] **Step 2: Live run (the user).** With the dev tunnel and backend running, invite a fresh address from the invitation service, open the email link, and walk the password path in the browser's Network tab. Record in the spike doc, with no ids or emails: the first remediation after the link, whether an email code is asked before the method choice, how Okta asks to enrol the password, how it asks to enrol the email code, and the `messages[].i18n.key` of a too-weak password.
- [ ] **Step 3: Events.** After the password path finishes, record the `okta_event_received` log lines (event types only) in the spike doc as S9. If a passkey path cannot run yet, say so.
- [ ] **Step 4: Update `IDX_MESSAGE_KEYS`** with any confirmed password-policy key and fix the mapper tests that use it. **Commit** `docs: live activation findings`.

---

### Task 1: Backend activation attempt

**Files:**
- Modify: `apps/bff-customer/src/app/signin/{okta_js_router.py,transactions.py,router.py,__init__.py}`, `packages/python/schemas/src/shared_api/schemas.py`, `packages/js/api-types/src/{api.ts,schemas/signin.ts,schemas/index.ts}`
- Test: `apps/bff-customer/tests/integration/test_signin_okta_js.py` (add)

**Interfaces:**
- Consumes: the existing `/auth/signin/okta/start` and `/complete`, `finish_signin`, `SigninTransaction`, `OktaStartResponse`.
- Produces:
  - `POST /auth/signin/okta/activation/start` (body `{}`, same-origin check, `10/minute`): creates an attempt with no email (`Step.OKTA_IDX_ACTIVATION`, mapped to the `email` step by `_current_step`), sets the attempt cookie, returns `OktaStartResponse(step="idx", state=...)`. `API_PATHS.signinOktaActivationStart`.
  - `/complete` on an activation attempt: skips the start-email comparison (there was none), still rejects an empty `sub` or email and a staff-domain token email, signs in with method `okta_idx_activation`, and answers `SigninStepResponse(step="account_ready", redirect_to=settings.post_login_path)` instead of `done`.

- [ ] **Step 1: Write failing tests:** `activation_start_sets_attempt_cookie_and_returns_state`, `activation_start_cross_origin_is_rejected`, `activation_complete_signs_in_and_returns_account_ready`, `activation_complete_rejects_staff_domain_token_email`, `activation_complete_rejects_empty_email`, `activation_complete_twice_mints_one_session`, `activation_complete_without_attempt_returns_failed_with_reference`, `activation_attempt_reports_email_step_on_state`, `activation_logs_never_contain_code_verifier_or_state`.
- [ ] **Step 2: Run to verify they fail:** `cd apps/bff-customer && poetry run pytest tests/integration/test_signin_okta_js.py -k activation -v` -> FAIL.
- [ ] **Step 3: Implement** the route and the completion branch; the attempt is deleted before the first `await`, as in the sign-in `/complete`. Keep the Pydantic and Zod contracts in the same commit.
- [ ] **Step 4: Run the new tests, the existing signin suites and the contract check** -> PASS. **Commit** `feat(bff-customer): okta_js activation start and completion`.

---

### Task 2: Open the link and choose the method

**Depends on:** Task 0 (S8: what Okta returns after the activation token) and Decision 1.

**Files:**
- Modify: `apps/web-customer/src/services/signin/{idxStepMapper.ts,oktaIdxTransport.ts}`, `apps/web-customer/src/services/signinTransport.ts`, `apps/web-customer/src/routes/activate.tsx`
- Test: `idxStepMapper.test.ts`, `oktaIdxTransport.test.ts`, `signinTransport.test.ts`

**Interfaces:**
- Consumes: Task 1 route; `idx.start({ activationToken, state })`; the shared bounded auto-step loop in `settle()`.
- Produces in `oktaIdxTransport.ts`, each returning `Promise<SigninStepResponse>`:
  - `idxActivationStart(token: string)`: `verify_email` (only if S8 shows Okta asks for an email code first) or `choose_method`; a used, expired or invalid token -> `invitation_expired`; an already-active account -> `existing_account`.
  - `idxActivationMethod(method: "passkey" | "password")`: selects the matching authenticator to enrol and returns `create_password` or `create_passkey`.
  - `idxActivationBack(passkeyUnavailable: boolean)`: returns `choose_method` (with `error: "passkey_failed"` when the flag is true).
  - `idxActivationVerify(code: string)` and `idxActivationResend()` if S8 requires the email verification step.
  - `signinTransport.ts` exports `postActivationStart, postActivationMethod, postActivationBack, postActivationVerify, postActivationResend` with the same types as `signinApi.ts`; `activate.tsx` imports them from `signinTransport`.

- [ ] **Step 1: Write failing tests:** `activation_token_starts_flow_and_maps_to_choose_method`, `used_activation_token_maps_to_invitation_expired`, `already_active_account_maps_to_existing_account`, `choose_password_returns_create_password`, `choose_passkey_returns_create_passkey_with_options`, `back_with_passkey_unavailable_marks_passkey_failed`, `activation_start_calls_bff_before_okta_and_never_requests_tokens`, `each_activation_export_follows_the_transport_flag`.
- [ ] **Step 2: Run** `pnpm --filter @lasso/web-customer test idx` -> FAIL. **Step 3: Implement.** **Step 4: Run** the web suite, typecheck, lint -> PASS.
- [ ] **Step 5: Manual check (the user):** the email link opens our app, then the method choice screen. **Commit** `feat(web-customer): open invitation link and choose method through okta-auth-js`.

---

### Task 3: Password path with the emailed code as MFA

**Depends on:** Task 2, Task 0 (S8: password and email enrolment steps, message keys).

**Files:**
- Modify: `apps/web-customer/src/services/signin/{idxStepMapper.ts,oktaIdxTransport.ts}`, `apps/web-customer/src/services/signinTransport.ts`, `apps/web-customer/src/routes/activate.tsx`
- Test: `idxStepMapper.test.ts`, `oktaIdxTransport.test.ts`

**Interfaces:**
- Consumes: `PASSWORD_RULES` and `PasswordRuleId` in `@lasso/api-types` (the screen already checks these before submit); Task 2 functions.
- Produces:
  - `idxActivationPassword(password: string)`: submits the password to Okta; success -> `enroll_mfa` (Okta has sent the 6-digit email code); Okta's policy rejection -> `create_password` with `error: "password_policy"` and `failedRules` (rule ids Okta's message keys map to, empty when unmapped).
  - `idxActivationMfa(code: string)`: wrong code -> `enroll_mfa` with `error: "invalid_code"`; expired -> `error: "code_expired"`; success -> completes through the BFF activation completion and returns `account_ready`.
  - `idxActivationMfaResend()`: resends the code, `enroll_mfa`.
  - `signinTransport.ts` exports `postActivationPassword, postActivationMfa, postActivationMfaResend`.

- [ ] **Step 1: Write failing tests:** `password_accepted_moves_to_enroll_mfa`, `okta_policy_rejection_keeps_create_password_with_error`, `unmapped_policy_rejection_keeps_create_password_with_empty_failed_rules`, `correct_email_code_completes_and_returns_account_ready`, `wrong_email_code_keeps_enroll_mfa_with_error`, `expired_email_code_can_be_resent`, `too_many_wrong_codes_maps_to_verification_locked_or_failed` (use the behaviour S8 shows), `password_and_code_are_not_stored_after_submit`.
- [ ] **Step 2: Run** -> FAIL. **Step 3: Implement.** **Step 4: Run** the web suite -> PASS.
- [ ] **Step 5: Manual check (the user), full password path:** link -> choose password -> create it (try a weak one first) -> enter the emailed code -> signed in, `GET /auth/me` returns 200. **Commit** `feat(web-customer): password and email code activation through okta-auth-js`.

---

### Task 4: Passkey path

**Depends on:** Task 2, Decision 1. The live test also depends on the RP ID domain decision (Decision 4).

**Files:**
- Modify: `apps/web-customer/src/services/signin/{idxStepMapper.ts,oktaIdxTransport.ts}`, `apps/web-customer/src/services/signinTransport.ts`
- Test: same test files

**Interfaces:**
- Consumes: `createPasskey(options)` in `apps/web-customer/src/lib/webauthn.ts` (needs `challenge`, `rp`, `user`, `pubKeyCredParams`, `authenticatorSelection`, `excludeCredentials`, `attestation`, `timeout`; returns `{id, rawId, type, response:{clientDataJSON, attestationObject, transports}}`); the SDK's `buildCredentialCreationOptions(activationData, authenticatorEnrollments)` and `getAttestation(credential)`.
- Produces:
  - `idxActivationMethod("passkey")` (Task 2) returns `create_passkey` with `passkeyOptions` built from Okta's activation data.
  - `idxActivationPasskey(credential: Record<string, unknown>)`: translates `clientDataJSON -> clientData`, `attestationObject -> attestation`, `transports -> transports` and submits them; success -> completes through the BFF and returns `account_ready` (the "yes" branch); Okta rejecting it, or any error -> `choose_method` with `error: "passkey_failed"` (the "no" branch, the screen marks passkey unavailable); if Okta still requires another authenticator afterwards (email), continue to `enroll_mfa`.
  - `signinTransport.ts` exports `postActivationPasskey`.

- [ ] **Step 1: Write failing tests:** `passkey_options_built_from_activation_data`, `passkey_attestation_is_translated_to_idx_credentials` (field by field, synthetic base64url), `valid_passkey_completes_and_returns_account_ready`, `passkey_rejected_returns_choose_method_with_passkey_failed`, `passkey_activation_continues_to_enroll_mfa_when_okta_requires_email`, `passkey_data_is_not_stored_or_logged`.
- [ ] **Step 2: Run** -> FAIL. **Step 3: Implement.** **Step 4: Run** the web suite -> PASS.
- [ ] **Step 5: Manual check (the user), once a domain allows passkeys:** link -> choose passkey -> create it -> signed in. Until then record "not testable yet" in the spike doc. **Commit** `feat(web-customer): passkey activation through okta-auth-js`.

---

### Task 5: Mark the invitation as completed for both paths

**Depends on:** Task 0 (S9: the event types).

**Files:**
- Modify: `apps/bff-customer/src/app/routes/okta_events.py`
- Test: `apps/bff-customer/tests/integration/test_okta_events.py` (add)

**Interfaces:**
- Consumes: `onboard_users.activate_by_okta_user_id(okta_user_id: str) -> bool`; the single `INVITATION_COMPLETED_EVENT` constant.
- Produces: `INVITATION_COMPLETED_EVENTS: frozenset[str]` holding every event type S9 shows ends an invitation (the password one, plus the passkey or enrolment one). A successful event of any of these types activates the `invited` user with that Okta id; unknown ids, users who are not `invited`, repeats and failed events change nothing.

- [ ] **Step 1: Write failing tests:** `password_completion_event_activates_invited_user` (existing behaviour), `passkey_completion_event_activates_invited_user`, `failed_completion_event_changes_nothing`, `unrelated_event_changes_nothing`, `repeated_event_is_idempotent`.
- [ ] **Step 2: Run** `cd apps/bff-customer && poetry run pytest tests/integration/test_okta_events.py -v` -> FAIL. **Step 3: Implement.** **Step 4: Run** it and the full bff-customer suite -> PASS. **Commit** `fix(bff-customer): activate invitees on every completion event`.

---

### Task 6: End-to-end check

- [ ] **Step 1: Gates:** `pnpm --filter @lasso/web-customer test`, `pnpm typecheck`, `pnpm lint`, and the bff-customer and auth-core suites -> PASS. Record any gate that fails for a reason that also fails on `dev`.
- [ ] **Step 2: Password path (the user), end to end:** invite a fresh address -> open the email link -> choose password -> create it -> emailed code -> signed in -> `GET /auth/me` returns the new user -> the database shows the user `active` after the event arrives.
- [ ] **Step 3: Edge cases (the user):** open the same link again (expected: existing account or expired screen), try a weak password, enter a wrong code, resend the code, refresh mid-flow.
- [ ] **Step 4: Record results in the spike doc.** The passkey path stays "not testable" until a domain is available. **Commit** `docs: sign-up and MFA end-to-end results`.

---

## Out of this plan

- A real domain, an Okta custom domain and the passkey RP ID (needed for the passkey live test and for production).
- The "resend my invitation" and "request a new invitation" screens, which still call old routes.
- Sign-in with a passkey after activation (already built in the sign-in work, also waiting for the domain).
- Customer name on the screens, and first-sign-in activation in `/me` (still switched off on purpose).

## Self-Review

- **Coverage:** choose method -> Task 2; password create, rules, save in Okta -> Task 3; email code as MFA -> Task 3; passkey create, register, yes/no -> Task 4; the `active` state for both paths -> Task 5; the backend attempt with no known email -> Task 1; Okta setup and live observation -> Task 0.
- **Gaps I found and put in the plan:** the enrollment policy that blocks passkey-only users (Decision 1), the event hook that only knows the password event (Task 5), the email-less backend start (Task 1), the unknown customer name (Decision 3), and the passkey live test that needs a domain (Decision 4).
- **Type consistency:** the `idxActivation*` names mirror the existing `postActivation*` names in `signinApi.ts`; `OktaStartResponse` is reused for the activation start; the new `Step.OKTA_IDX_ACTIVATION` appears only in Task 1.
- **Open dependencies:** Tasks 2 to 5 each need the Task 0 observations first; passkey live testing needs a domain.
