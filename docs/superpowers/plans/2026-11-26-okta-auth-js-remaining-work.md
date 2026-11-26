# okta-auth-js Sign-in: Remaining Work Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish the okta-auth-js customer sign-in so that login with MFA, login with a passkey, password reset, account recovery and the invitation flow all run on our own screens, with Okta supplying state only and no Okta-hosted page.

**Architecture:** Unchanged from `docs/superpowers/plans/2026-11-26-customer-signin-okta-auth-js.md`: React runs okta-auth-js (IDX, Interaction Code); `oktaIdxTransport.ts` maps each IDX state to the existing `SigninStepResponse`; the backend (`/auth/signin/okta/start`, `/complete`) binds the attempt, redeems the interaction code with the client secret and creates the session. This plan adds the missing flows to that adapter and wires the remaining screens to the transport switch.

**Tech Stack:** `@okta/okta-auth-js` 8.0.1 (its `webauthn` helpers `buildCredentialRequestOptions` and `getAssertion`, `idx.start({ activationToken | recoveryToken })`, flows register / recoverPassword / unlockAccount / authenticate), React 19, TanStack Query/Router, Vitest, FastAPI, pytest.

**Spec:** The five requirements below (from the user), the first plan (`docs/superpowers/plans/2026-11-26-customer-signin-okta-auth-js.md`) and the live-run findings in `docs/superpowers/spikes/2026-11-okta-auth-js-spike.md`. Whichever route is finalized must support all of these without needing any presentation logic from Okta:

- Login - with MFA
- Login - with passkey
- Password reset - with MFA
- Account recovery - with email MFA
- Invitation flow - once the user clicks the link, they come to our UI, not Okta's

## Global Constraints

- Staff sign-in must not change: no edits to `apps/bff-internal`, `/auth/login`, `/auth/callback`, or the staff handoff in `signin/router.py:identify`.
- TanStack Query for server state; no raw `fetch` in components (calls live in `apps/web-customer/src/services/`); no `console.*` or frontend logger.
- Zod schemas in `packages/js/api-types/src/schemas/`, Pydantic v2 in `packages/python/schemas/src/shared_api/`; keep them in sync in one commit; API paths in `packages/js/api-types/src/api.ts`; never hardcode strings that exist in shared schemas.
- All TypeScript strict. Python 3.11+, ruff. Backend logging per ADR-0005: no secrets, codes, tokens, emails or PII in logs.
- Passwords, codes and passkey assertions are never stored or logged; tokens are never requested by the browser (`exchangeCodeForTokens: false` on every IDX call).
- Tests use synthetic values only: no real Okta ids, state handles, emails or user data in any test, doc or commit.
- Every Okta-specific string (remediation names, authenticator keys, message keys) lives in the SPIKE-DEPENDENT constants block at the top of `apps/web-customer/src/services/signin/idxStepMapper.ts`.
- Anything the mapper or transport does not recognise ends on the failed screen (fail closed); a thrown error is never an unhandled rejection.
- Default (`gateway`) behaviour and the mock-gateway tests stay unchanged. Both flags stay off outside local dev until the first plan's Enablement checklist is complete.

## Decisions needed from the user before the marked tasks

1. **Passkey shape (before Task 2):** passkey-first (offered after the email, replaces password and code), passkey as an alternative second factor after the password, or both. This plan builds passkey-first in Task 2 and the second-factor choice in Task 3; skip Task 3 if not wanted.
2. **Recovery and invitation links (before Tasks 5 and 6):** the existing screens expect emailed links (`/reset-password?token=`, `/activate?token=`). That needs Okta email templates changed to link to our app with `${recoveryToken}` / `${activationToken}`. If McKesson prefers emailed codes instead, Tasks 5 and 6 change shape.
3. **Account unlock:** self-service unlock is not in this plan. Embedded unlock ignores the recovery methods set in Okta's Account Management policy; decide between the Okta admin API through the backend, the hosted page, or help desk.

## Review Focus

1. **The browser cannot do WebAuthn, or the user cancels the prompt:** the user can still sign in another way, never a dead end. -> Task 2 test `passkey_cancelled_keeps_fallback_to_password`.
2. **A passkey is enrolled but Okta's policy does not offer it:** no passkey step, no stuck screen, and password sign-in still works. -> Task 2 test `passkey_not_offered_never_returns_passkey_step`.
3. **Both factors offered after the password:** the app never silently picks one for a user who has both. -> Task 3 test `both_factors_offered_shows_choice_on_code_step`.
4. **The session has no refresh token:** sign-in still completes and the session does not error. -> Task 1 test `complete_without_refresh_token_still_signs_in`.
5. **Recovery or activation link used twice or expired:** the existing expired or existing-account screen, not the failed screen with no reference. -> Task 5 test `used_recovery_token_maps_to_reset_expired`, Task 6 test `used_activation_token_maps_to_invitation_expired`.

---

## File Structure

| File | Responsibility |
|---|---|
| `docs/superpowers/spikes/2026-11-okta-auth-js-spike.md` (modify) | Live findings per question; decision record |
| `apps/web-customer/src/lib/signin/oktaAuthClient.ts` (modify) | Scopes |
| `apps/web-customer/src/services/signin/idxStepMapper.ts` (modify) | Pure map IDX -> `SigninStepResponse`, all Okta strings |
| `apps/web-customer/src/services/signin/oktaIdxTransport.ts` (modify) | Passkey, recovery and activation adapter functions |
| `apps/web-customer/src/services/signinTransport.ts` (modify) | Switch exports for the new functions |
| `apps/web-customer/src/routes/{recovery,activate}.tsx`, `routes/login/not-activated.tsx` (modify) | Import from `signinTransport` |
| `apps/web-customer/src/routes/login/verify.tsx`, `content/signinCopy.ts` (modify, Task 3) | Passkey alternative on the code screen |

---

### Task 0: Baseline gate and live login verification (human plus one agent)

**Files:**
- Modify: `docs/superpowers/spikes/2026-11-okta-auth-js-spike.md`
- Modify (only if the live run shows different keys): `apps/web-customer/src/services/signin/idxStepMapper.ts`, `idxStepMapper.test.ts`

**Interfaces:**
- Produces: the observed Okta message keys for wrong password, wrong code, expired code, locked account, written into `IDX_MESSAGE_KEYS`; a recorded result for spike S1-S3.

- [ ] **Step 1: Baseline.** On a clean checkout of `dev` (separate worktree), run `pnpm verify`; record whether `typecheck:db` fails on `packages/python/db-migrations/tests/integration/test_migration_paths.py:206` there too. Re-run `pnpm --filter @lasso/web-customer test` three times on a cold install and record whether the earlier 9-test failure reproduces. Write both results in the spike doc.
- [ ] **Step 2: Live login (the user).** Sign in with a customer-org user: email, password, emailed code. Record in the spike doc: the remediation names seen, whether the interaction code reaches `/complete`, and the backend `okta_idx_completed` log line. Mark S1-S3 only after a session cookie is set and `GET /auth/me` returns 200.
- [ ] **Step 3: Message keys (the user, then an agent).** Submit a wrong password, a wrong code and (separately) let a code expire; send the Okta `messages[].i18n.key` values only. Replace the guessed values in `IDX_MESSAGE_KEYS` and update the mapper tests that use them.
- [ ] **Step 4: Run** `pnpm --filter @lasso/web-customer test` -> all pass. **Commit** `docs: live login results and confirmed Okta message keys`.

---

### Task 1: Request a refresh token

**Files:**
- Modify: `apps/web-customer/src/lib/signin/oktaAuthClient.ts`, `apps/bff-customer/src/app/signin/okta_js_router.py` (only if the test shows a gap)
- Test: `apps/web-customer/src/lib/signin/oktaAuthClient.test.ts` (create), `apps/bff-customer/tests/integration/test_signin_okta_js.py` (add)

**Interfaces:**
- Consumes: `getOktaAuthClient(): OktaAuth`; the session backend's handling of `TokenSet.refresh_token`.
- Produces: the IDX request scope `openid profile email offline_access`; a session that works with and without a refresh token. The Okta app must also allow the Refresh Token grant (admin task).

- [ ] **Step 1: Write failing tests.** Web: `oktaAuthClient_requests_offline_access_scope` (asserts `scopes` equals `["openid","profile","email","offline_access"]`) and `oktaAuthClient_never_enables_token_storage`. BFF: `complete_with_refresh_token_stores_it` (the `TokenSet` passed to the session backend carries the refresh token) and `complete_without_refresh_token_still_signs_in` (token response without `refresh_token` still returns `done` with a session cookie).
- [ ] **Step 2: Run to verify they fail:** `pnpm --filter @lasso/web-customer test oktaAuthClient` and `cd apps/bff-customer && poetry run pytest tests/integration/test_signin_okta_js.py -k refresh -v`.
- [ ] **Step 3: Set the scopes in `getOktaAuthClient`.** Fix the backend only if the without-refresh test fails; the session must not error.
- [ ] **Step 4: Run the new tests, the full web suite and the full bff-customer suite** -> PASS. **Commit** `fix: request offline_access so sign-in gets a refresh token`.

---

### Task 2: Passkey-first sign-in

**Depends on:** Decision 1 and the S4 findings from Task 0's live run (passkey user, policy allowing the passkey).

**Files:**
- Modify: `apps/web-customer/src/services/signin/{idxStepMapper.ts,oktaIdxTransport.ts}`
- Test: `idxStepMapper.test.ts`, `oktaIdxTransport.test.ts` (same folder)

**Interfaces:**
- Consumes: `getPasskey(options)` in `apps/web-customer/src/lib/webauthn.ts` (needs `challenge` base64url string, optional `rpId`, `allowCredentials: [{id}]`, `userVerification`, `timeout`; returns `{id, rawId, type, response:{clientDataJSON, authenticatorData, signature, userHandle}}`); the SDK's `OktaAuth.webauthn.getAssertion` encoding and `contextualData.challengeData` on the WebAuthn authenticator (verify the exact path in the installed SDK and against the live response).
- Produces:
  - `idxPasskeyOptions(): Promise<SigninStepResponse>`: selects the WebAuthn authenticator, returns `{ step: "passkey", hasPasskey: true, passkeyOptions }` built from the challenge data and the enrolled credential ids.
  - `idxPasskeySignin(credential: Record<string, unknown>): Promise<SigninStepResponse>`: maps `clientDataJSON -> clientData`, `authenticatorData -> authenticatorData`, `signature -> signatureData` and submits them as `credentials`; success goes to the existing complete path.
  - `idxSwitchMethod(method: "password" | "passkey"): Promise<SigninStepResponse>`: selects the matching authenticator.
  - `mapIdxTransaction`: after identify, when the WebAuthn authenticator is among the offered ones the first screen is `passkey` (account has a passkey), otherwise `password`; `hasPasskey` is true only when WebAuthn is offered.

- [ ] **Step 1: Write failing tests.** Mapper: `webauthn_offered_after_identify_maps_to_passkey_step`, `passkey_not_offered_never_returns_passkey_step`, `has_passkey_true_only_when_webauthn_offered`. Transport: `passkey_options_built_from_challenge_data` (synthetic base64url challenge, rpId, one enrolled credential id), `passkey_assertion_is_translated_to_idx_credentials` (field by field), `valid_passkey_completes_via_bff_and_returns_done`, `rejected_assertion_maps_to_passkey_failed`, `switch_to_password_selects_password_authenticator`, `passkey_cancelled_keeps_fallback_to_password` (a rejected prompt does not clear the transaction and the password path still works).
- [ ] **Step 2: Run** `pnpm --filter @lasso/web-customer test idx` -> FAIL.
- [ ] **Step 3: Implement** the functions above, replacing the passkey stubs in `oktaIdxTransport.ts`; selection and loop bound reuse the existing `settle()` machinery (shared bound, fail closed on any other authenticator).
- [ ] **Step 4: Run the web suite, typecheck, lint** -> PASS.
- [ ] **Step 5: Manual check (the user):** a customer with an enrolled passkey and the policy allowing it signs in with the passkey; the same user can switch to password; a user without a passkey sees the password screen. Record the result in the spike doc (S4). **Commit** `feat(web-customer): passkey sign-in through okta-auth-js`.

---

### Task 3: Passkey as an alternative second factor (skip if Decision 1 excludes it)

**Files:**
- Modify: `apps/web-customer/src/services/signin/{idxStepMapper.ts,oktaIdxTransport.ts}`, `apps/web-customer/src/routes/login/verify.tsx`, `apps/web-customer/src/content/signinCopy.ts`
- Test: `idxStepMapper.test.ts`, `oktaIdxTransport.test.ts`, `apps/web-customer/src/routes/login/verify.test.tsx` (create)

**Interfaces:**
- Consumes: Task 2 functions; `SigninStepResponse.hasPasskey`.
- Produces: after the password, when both Email and WebAuthn are offered, the `code` step is returned with `hasPasskey: true` (email is still the default, as now); the code screen shows a secondary action "Use a passkey instead" that calls `postSwitchMethod("passkey")` and then the existing passkey screen; from there the way back is to the email code, not to the password (decide the copy with the user; the existing 3.3 copy says "password").

- [ ] **Step 1: Write failing tests.** `both_factors_offered_shows_choice_on_code_step` (mapper/transport: `code` step with `hasPasskey: true`), `only_email_offered_has_no_passkey_action`, and a screen test `verify_screen_shows_passkey_action_only_when_has_passkey`.
- [ ] **Step 2: Run** -> FAIL. **Step 3: Implement** the three changes. **Step 4: Run the web suite** -> PASS.
- [ ] **Step 5: Manual check (the user)** with a user who has both factors. **Commit** `feat(web-customer): offer passkey as an alternative second factor`.

---

### Task 4: Wire the remaining transport exports

**Files:**
- Modify: `apps/web-customer/src/services/signinTransport.ts`, `apps/web-customer/src/routes/recovery.tsx`, `apps/web-customer/src/routes/activate.tsx`, `apps/web-customer/src/routes/login/not-activated.tsx`
- Test: `apps/web-customer/src/services/signinTransport.test.ts`

**Interfaces:**
- Produces in `signinTransport.ts`, each choosing `idx.*` or `gateway.*` per call, with the same types as `signinApi.ts`: `postRecoveryStart, postRecoveryResend, postRecoveryToken, postRecoveryPassword, postActivationStart, postActivationVerify, postActivationResend, postActivationMethod, postActivationBack, postActivationPasskey, postActivationPassword, postActivationMfa, postActivationMfaResend, postRequestInvitation, postLockedResendInvitation, postResendInvitation`. Until Tasks 5 and 6 exist, the `idx.*` side throws "okta_js not implemented", which `useStepAction` turns into the existing recover path.

- [ ] **Step 1: Failing test:** `each_new_export_follows_the_transport_flag` (parameterised over the names above). **Step 2: Run** -> FAIL. **Step 3: Implement** the exports and change the three screens to import from `signinTransport`. **Step 4: Run** the web suite, typecheck, lint -> PASS (gateway behaviour unchanged). **Step 5: Commit** `refactor(web-customer): route recovery and activation through the transport switch`.

---

### Task 5: Password reset, forced password change and recovery with email

**Depends on:** Decision 2 and the S6 findings (live recovery run, Okta Forgot Password email template pointing at `/reset-password?token=${recoveryToken}`).

**Files:**
- Modify: `apps/web-customer/src/services/signin/{idxStepMapper.ts,oktaIdxTransport.ts}`
- Test: same two test files

**Interfaces:**
- Consumes: Task 4 exports; `idx.recoverPassword` and `idx.start({ recoveryToken })`.
- Produces: `idxRecoveryStart(email)` -> `reset_sent`; `idxRecoveryToken(token)` -> `set_new_password` (or `reset_expired`); `idxRecoveryPassword(password)` -> `password_updated` (or `set_new_password` with `error: "password_policy"` and `failedRules`); `idxRecoveryResend()` -> `reset_sent`; mapper: a `reset-authenticator` (new password) remediation during **sign-in** (expired or admin-reset password) maps to `set_new_password`; invalid or used recovery token -> `reset_expired`. If S6 shows an email-verification step before the new password, it maps to the existing code screen.

- [ ] **Step 1: Failing tests:** `recovery_start_maps_to_reset_sent`, `recovery_token_maps_to_set_new_password`, `used_recovery_token_maps_to_reset_expired`, `new_password_step_maps_to_password_updated_on_success`, `policy_failure_returns_failed_rules`, `expired_password_during_signin_routes_to_set_new_password`, `recovery_never_reveals_whether_the_account_exists` (unknown email also returns `reset_sent`).
- [ ] **Step 2: Run** -> FAIL. **Step 3: Implement.** **Step 4: Run** the web suite -> PASS.
- [ ] **Step 5: Manual check (the user):** forgot password -> email link -> new password -> sign in; reuse the link; set a password that breaks the policy. Record in the spike doc. **Commit** `feat(web-customer): password reset and forced change through okta-auth-js`.

---

### Task 6: Invitation flow on our UI

**Depends on:** Decision 2, an Okta admin changing the User Activation email template to link to `<our app>/activate?token=${activationToken}` (docs/okta-email-templates/ holds the intended template), and a live activation run that records the remediation order.

**Files:**
- Modify: `apps/web-customer/src/services/signin/{idxStepMapper.ts,oktaIdxTransport.ts}`
- Test: same two test files

**Interfaces:**
- Consumes: Task 4 exports; `idx.start({ activationToken })`; existing steps `verify_email, choose_method, create_passkey, create_password, enroll_mfa, account_ready, invitation_expired, existing_account, verification_locked`.
- Produces: `idxActivationStart(token)` plus one function per `postActivation*` export from Task 4, each returning the matching existing step. Activation ends signed in through the same `/complete` path (`account_ready`). Order and step names come from the live run, not from the mock gateway.

- [ ] **Step 1: Failing tests:** `activation_token_starts_flow_and_maps_to_verify_email`, `used_activation_token_maps_to_invitation_expired`, `already_active_account_maps_to_existing_account`, `password_path_ends_with_second_factor_enrollment`, `passkey_path_ends_signed_in`, `too_many_wrong_codes_maps_to_verification_locked`, `activation_never_requests_tokens_in_the_browser`.
- [ ] **Step 2: Run** -> FAIL. **Step 3: Implement.** **Step 4: Run** the web suite -> PASS.
- [ ] **Step 5: Manual check (the user):** invite a fresh address, open the email link (it must open our app, not Okta), finish activation, land signed in. Record in the spike doc. **Commit** `feat(web-customer): invitation activation through okta-auth-js`.

---

### Task 7: Cleanup of parked findings

**Files:**
- Modify: `apps/bff-customer/src/app/signin/okta_js_router.py`, `apps/web-customer/src/services/signinTransport.ts`, test files named below
- Test: existing test files

- [ ] **Step 1: Failing tests:** `complete_failure_logs_one_error_line` (one ERROR per failed completion, not two or three), `signed_in_identity_email_is_lowercased`, `getOktaAuthClient_throws_clear_error_when_unconfigured`.
- [ ] **Step 2: Implement:** keep one ERROR log per failure (drop the duplicate `signin_gateway_error` for this route, add `duration_ms` to the JWKS verify step); store the lowercased token email on the identity; load `oktaIdxTransport` with a dynamic `import()` so auth-js stays out of the main bundle when the flag is off; remove the unused `OktaStartRequestSchema` export only if nothing uses it.
- [ ] **Step 3: Run** the full bff-customer and web suites, typecheck, lint -> PASS. **Commit** `chore: tidy okta_js logging, identity email and bundle size`.

---

## Out of this plan

- A shared store for sign-in attempts (they are in memory, so one instance only), the deployed Content Security Policy for Okta, the Okta Trusted Origin for the deployed origin, and the Okta admin changes (passkey in the sign-in policy, email templates, refresh-token grant). These are the first plan's Enablement checklist.
- Self-service account unlock (Decision 3).

## Self-Review

- **Coverage:** login with MFA -> Task 0 (finish and confirm) and Task 1; login with passkey -> Tasks 2 and 3; password reset and recovery with email -> Task 5; invitation flow on our UI -> Task 6; the supporting screen wiring -> Task 4. The "no Okta presentation logic" requirement is met by the architecture and checked manually in Tasks 5 and 6 (the link must open our app).
- **Open dependencies:** Tasks 2, 5 and 6 each need a live Okta run and Okta admin changes first; the plan marks the dependency on each task and the user decisions at the top.
- **Type consistency:** `idxPasskeyOptions/idxPasskeySignin/idxSwitchMethod` match the stubs already in `oktaIdxTransport.ts`; the new `post*` names in Task 4 match `signinApi.ts`.
