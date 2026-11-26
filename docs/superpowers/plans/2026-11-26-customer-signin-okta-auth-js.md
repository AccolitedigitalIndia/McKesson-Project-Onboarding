# Customer Sign-in with okta-auth-js Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Customers sign in on the existing React screens as email -> password -> emailed code, or email -> passkey, with Okta Identity Engine enforcing the policy and `okta-auth-js` driving the Okta conversation in the browser.

**Architecture:** React runs `okta-auth-js` (IDX, Interaction Code) and an adapter turns each IDX state into the existing `SigninStepResponse`, so the screens, `goToStep` and the route tree stay as they are. The browser never receives tokens: on the last step it sends the interaction code (plus the PKCE verifier) to a new `bff-customer` route, which redeems it at Okta with the client secret, verifies the ID token and creates the normal session cookie through the existing `finish_signin`. The BFF binds each attempt to a server-side transaction cookie, so a code can only be completed in the browser that started the attempt.

**Tech Stack:** `@okta/okta-auth-js` ^8.0.1 (already in `packages/js/auth`), React 19, TanStack Query/Router, Vitest, FastAPI, httpx, pytest.

**Spec:** No spec document exists. Requirements come from the request ("email -> entry -> password -> email OTP or enrolled passkey; Okta Identity Engine enforces policy; backend keeps a sign-in transaction; frontend renders the next screen; staff sign-in untouched") and the research in this session. **This plan deliberately weakens one stated requirement:** the backend holds only the *attempt* (binding, rate limits, audit of start and completion), not each step, because the browser drives IDX. Confirm that trade-off before starting (see Task 0 gate).

## Global Constraints

- Staff sign-in must not change: no edits to `apps/bff-internal`, `packages/python/auth-core` behaviour, `/auth/login`, `/auth/callback`, or the staff-domain handoff in `signin/router.py:identify`.
- TanStack Query for server state; no raw `fetch` in components (calls live in `apps/web-customer/src/services/`).
- Zod schemas in `packages/js/api-types/src/schemas/`, Pydantic v2 in `packages/python/schemas/src/shared_api/`; API paths in `packages/js/api-types/src/api.ts`; never hardcode strings that exist in shared schemas.
- All TypeScript strict. Python 3.11+, ruff.
- Backend logging per ADR-0005 in the same change: `snake_case` noun + past-tense verb events, `duration_ms` on outbound Okta calls, never log passwords, codes, interaction codes, verifiers, tokens, emails or request bodies; log the email fingerprint (`email_fingerprint`) and `idp_user_id` only.
- No frontend logger or `console.*` logging.
- Passwords and codes never enter the React Query cache: mutations use `gcTime: 0` (existing pattern in `useSignin.ts`).
- Existing mock-gateway behaviour and tests (`test_signin_flow.py`, `test_signin_phase3.py`) must keep passing unchanged.

## Review Focus

1. **Refresh mid-flow** (reload on `/login/verify`): resume the right screen from the saved auth-js transaction, or restart cleanly at email. Never a blank screen. -> Task 3 test `resumes_code_step_after_reload`.
2. **Unexpected IDX step** (Okta policy changed, a remediation we don't know): show the generic failed screen, never a stuck spinner. -> Task 3 test `unknown_remediation_maps_to_failed`.
3. **Okta unreachable or CORS-blocked from the browser**: failed screen with retry, no unhandled rejection. -> Task 3 test `network_error_maps_to_failed`.
4. **Same attempt completed twice** (two tabs, double click): at most one session. -> Task 1 test `complete_twice_mints_one_session`.
5. **Interaction code expires or is replayed** between Okta success and BFF completion: failed screen with reference, no session. -> Task 1 test `complete_with_rejected_code_returns_failed`.

---

## File Structure

| File | Responsibility |
|---|---|
| `docs/superpowers/spikes/2026-11-okta-auth-js-spike.md` (create) | Spike findings and the go/no-go decision (Task 0) |
| `packages/python/auth-core/src/auth_core/session_login/oidc_client.py` (modify) | `exchange_interaction_code` next to `exchange_code` |
| `apps/bff-customer/src/app/signin/okta_js_router.py` (create) | `POST /auth/signin/okta/start` and `/complete` |
| `apps/bff-customer/src/app/signin/config.py`, `transactions.py`, `router.py`, `__init__.py` (modify) | `SIGNIN_TRANSPORT`, `Step.OKTA_IDX`, `/state` mapping, router mount |
| `packages/python/schemas/.../schemas.py`, `packages/js/api-types/src/schemas/signin.ts`, `api.ts`, `env.ts` (modify) | Start/complete schemas, paths, `WEB_ENV.signinTransport`, Okta public config |
| `apps/web-customer/src/lib/signin/oktaAuthClient.ts` (create) | The single configured `OktaAuth` instance |
| `apps/web-customer/src/services/signin/idxStepMapper.ts` (create) | Pure map: IDX transaction -> `SigninStepResponse` |
| `apps/web-customer/src/services/signin/oktaIdxTransport.ts` (create) | Same function names as `signinApi.ts`, backed by auth-js + the two BFF routes |
| `apps/web-customer/src/services/signinTransport.ts` (create), `hooks/signin/useSignin.ts` (modify) | Picks gateway or okta_js transport; hooks import from it |

---

### Task 0: Spike against the dev Okta org (decision gate, no production code)

**Files:**
- Create: `docs/superpowers/spikes/2026-11-okta-auth-js-spike.md`
- Scratch scripts go in the scratchpad directory, not the repo.

**Interfaces:**
- Produces: a written answer to each question below, with the exact auth-js calls, remediation names and request shapes observed. Tasks 2-5 read it.

Prerequisites an Okta admin must apply first (OKTA-CR-001/003, not applied today): Interaction Code grant enabled on the customer app and org ("Embedded widget sign-in support"), the web origin added as a Trusted Origin (CORS and redirect), app sign-in policy Password + Email, and the Passkey (FIDO2 WebAuthn) authenticator for the passkey question.

- [ ] **Step 1: Answer S1-S3 (sign-in must pass or stop).**
  - S1: A browser using the confidential Web app's `clientId` completes `idx.start` -> identify -> password -> email code and receives an `interactionCode` when `exchangeCodeForTokens: false` is passed on the final call.
  - S2: A server-side `POST {issuer}/v1/token` with `grant_type=interaction_code`, `interaction_code`, `code_verifier`, client id and secret (form-encoded) returns tokens, and the ID token verifies with `auth_core.oidc.verify_oidc_token`.
  - S3: The sequence only works with the Password + Email policy; Email cannot be a first factor.
- [ ] **Step 2: Answer S4-S7.**
  - S4 (passkey): which remediation auth-js returns for a user with a passkey, how the WebAuthn challenge appears, and the exact field names and encoding auth-js needs back from `navigator.credentials.get` (compare with the output of `apps/web-customer/src/lib/webauthn.ts:getPasskey`).
  - S5: the Okta System Log shows the browser's real IP for these sign-ins.
  - S6: the remediation names and flow for `idx.recoverPassword`, an expired or admin-reset password during sign-in, and `idx.unlockAccount`, including whether unlock offers the authenticators McKesson expects (known gap: embedded unlock ignores Account Management policy recovery authenticators).
  - S7: pin an auth-js version; 8.x is step mode (`idx.proceed({ step })`).
- [ ] **Step 3: Write the findings and the decision.**
  - S1, S2 and S3 pass: continue to Task 1.
  - Any of them fails: stop, fall back to the Okta-hosted redirect (`/auth/login`, already built) for all sign-in, and drop this plan.
  - S4 fails: build Tasks 1-3 and 5, skip Task 4, and send passkey users to the hosted redirect.
- [ ] **Step 4: Commit** `docs: okta-auth-js spike findings`.

---

### Task 1: BFF start and complete routes

**Files:**
- Modify: `packages/python/auth-core/src/auth_core/session_login/oidc_client.py`, `apps/bff-customer/src/app/signin/{config,transactions,router,__init__}.py`, `packages/python/schemas/src/shared_api/schemas.py`
- Create: `apps/bff-customer/src/app/signin/okta_js_router.py`
- Test: `packages/python/auth-core/tests/test_oidc_client.py` (add), `apps/bff-customer/tests/integration/test_signin_okta_js.py` (create)

**Interfaces:**
- Consumes: `finish_signin(request, response, settings, store, signin, txn_id, identity, method)` (`router.py:161`); `SignedInIdentity`; `verify_oidc_token(token, *, jwks_url, issuer, audience, nonce=None)`; `auth_context_from_claims`; `require_same_origin`; `limiter`.
- Produces:
  - `async def exchange_interaction_code(client: httpx.AsyncClient, settings: Settings, *, interaction_code: str, verifier: str, dpop_key: DPoPKey | None = None) -> TokenSet`
  - Env `SIGNIN_TRANSPORT` = `gateway` (default) | `okta_js`; `SigninConfig.transport`.
  - `Step.OKTA_IDX = "okta_idx"`; `_current_step` returns the `email` step for it.
  - `POST /auth/signin/okta/start` body `OktaStartRequest{email: EmailStr}` -> `OktaStartResponse{step: Literal["staff","idx"], redirect_to: str | None, state: str | None}`. Staff emails get `step="staff"` with the same redirect `identify` builds; customers get `step="idx"`, a transaction cookie, and a random `state`.
  - `POST /auth/signin/okta/complete` body `OktaCompleteRequest{state, interaction_code, code_verifier}` -> `SigninStepResponse` (`done` with `redirect_to`, or `failed` with `reference`). Both routes: same-origin check, `10/minute` per client.
  - Zod mirrors `OktaStartResponseSchema` / `OktaCompleteRequestSchema` and `API_PATHS.signinOktaStart` / `signinOktaComplete` are added in Task 2.

- [ ] **Step 1: Write failing tests.** In `test_oidc_client.py`: `exchange_interaction_code_posts_form_with_secret_and_verifier` (MockTransport; asserts `grant_type=interaction_code`, the secret and verifier in the form body, returns `TokenSet`). In `test_signin_okta_js.py` (TestClient, Okta `/token` and JWKS via MockTransport, `SIGNIN_TRANSPORT=okta_js`):
  - `start_staff_email_returns_staff_redirect`
  - `start_customer_sets_txn_cookie_and_returns_state`
  - `start_cross_origin_is_rejected` (403)
  - `complete_without_txn_cookie_creates_no_session`
  - `complete_with_wrong_state_creates_no_session`
  - `complete_success_sets_session_cookie_and_returns_done`
  - `complete_replaces_existing_session_id` (no fixation)
  - `complete_twice_mints_one_session`
  - `complete_with_rejected_code_returns_failed` (token endpoint 400; response step `failed` with `MCK-AUTH` reference; no session cookie)
  - `complete_with_bad_issuer_id_token_returns_failed`
  - `state_after_start_reports_email_step`
  - `logs_never_contain_code_verifier_or_interaction_code` (caplog)
- [ ] **Step 2: Run to verify they fail:** `cd apps/bff-customer && poetry run pytest tests/integration/test_signin_okta_js.py -v` -> FAIL (module missing).
- [ ] **Step 3: Implement** the signatures above. `complete` order: get txn by cookie and require `Step.OKTA_IDX`, constant-time compare `state`, reserve the attempt (delete or mark the txn before awaiting Okta, same reasoning as `code_attempts` in `router.py`), exchange, verify the ID token, build `SignedInIdentity` from `auth_context_from_claims`, call `finish_signin(..., method="okta_idx")`. Provider failures (`TokenError`, httpx errors, `InvalidTokenError`) become the existing `failed(...)` response. Log `okta_idx_started`, `okta_idx_completed` and `okta_idx_failed` (with `reference`, `stage`, `duration_ms`).
- [ ] **Step 4: Run the new tests plus the existing signin suites:** `poetry run pytest tests/integration/test_signin_flow.py tests/integration/test_signin_phase3.py tests/integration/test_signin_okta_js.py` -> all PASS.
- [ ] **Step 5: Run `pnpm lint:python`** -> clean. **Commit** `feat(bff-customer): okta_js sign-in start and complete routes`.

---

### Task 2: Web client, config and transport switch

**Files:**
- Modify: `packages/js/api-types/src/{env.ts,api.ts,schemas/signin.ts,schemas/index.ts}`, `apps/web-customer/package.json`, `apps/web-customer/src/hooks/signin/useSignin.ts`
- Create: `apps/web-customer/src/lib/signin/oktaAuthClient.ts`, `apps/web-customer/src/services/signinTransport.ts`
- Test: `apps/web-customer/src/services/signinTransport.test.ts`

**Interfaces:**
- Consumes: `WEB_ENV`, `API_PATHS`, the `signinApi.ts` exports.
- Produces:
  - `WEB_ENV.signinTransport: "gateway" | "okta_js"` (from `VITE_SIGNIN_TRANSPORT`, default `gateway`), `WEB_ENV.oktaIssuer`, `WEB_ENV.oktaClientId` (public values; no secret ever).
  - `getOktaAuthClient(): OktaAuth` (lazy singleton; throws a clear error when issuer or client id is missing; tokens are never stored: do not enable the token manager).
  - `signinTransport.ts` exports `fetchSigninState, postIdentify, postPassword, postCode, postResendCode, postCancelSignin, postPasskeyOptions, postPasskeySignin, postSwitchMethod` with the same types as `signinApi.ts`, choosing the implementation by `WEB_ENV.signinTransport`.
  - `useSignin.ts` imports those from `signinTransport` instead of `signinApi`.

- [ ] **Step 1: Failing test** `signinTransport.test.ts`: with transport `gateway`, `postIdentify` calls `signinApi.postIdentify`; with `okta_js`, it calls the (mocked) `oktaIdxTransport.idxIdentify`.
- [ ] **Step 2: Run:** `pnpm --filter web-customer test signinTransport` -> FAIL.
- [ ] **Step 3: Implement.** Add `@okta/okta-auth-js` to `web-customer` at the version `packages/js/auth` uses. Add the env getters with `getEnv`. Until Task 3 exists, `oktaIdxTransport.ts` exports stubs that throw.
- [ ] **Step 4: Run** `pnpm --filter web-customer test` and `pnpm typecheck` -> PASS.
- [ ] **Step 5: Commit** `feat(web-customer): sign-in transport switch and auth-js client`.

---

### Task 3: Password then email code adapter

**Files:**
- Create: `apps/web-customer/src/services/signin/idxStepMapper.ts`, `apps/web-customer/src/services/signin/oktaIdxTransport.ts`
- Test: `apps/web-customer/src/services/signin/idxStepMapper.test.ts`, `apps/web-customer/src/services/signin/oktaIdxTransport.test.ts`

**Interfaces:**
- Consumes: `getOktaAuthClient()`, Task 1 routes via `signinFetch`-style helpers, `SigninStepResponse` (`packages/js/api-types/src/schemas/signin.ts`), the exact auth-js calls recorded in the Task 0 findings.
- Produces:
  - `mapIdxTransaction(tx: IdxTransaction): SigninStepResponse` (pure). Mapping: identify remediation -> `email`; password challenge -> `password`; email authenticator challenge -> `code` (with `maxAttempts` unset); wrong password message -> `password` + `error: "invalid_password"`; wrong or expired code -> `code` + `invalid_code` / `code_expired`; locked-account message -> `locked`; terminal transaction with `interactionCode` is NOT mapped here (the transport completes it); any other status or remediation -> `failed`.
  - `idxIdentify(email: string): Promise<SigninStepResponse>`: calls BFF `/auth/signin/okta/start` first (staff handoff and attempt binding), then `idx.start` with the returned `state` and `proceed({ step: "identify" })`; returns the mapped step.
  - `idxPassword(password)`, `idxCode(code)`, `idxResendCode()`, `idxCancel()`, `idxState()`: `idxState` reads the saved auth-js transaction (resume); on the last IDX call the transport passes `exchangeCodeForTokens: false`, posts `{state, interaction_code, code_verifier}` to `/auth/signin/okta/complete`, clears the saved transaction, and returns the BFF's `SigninStepResponse`.
  - Every auth-js or network exception is caught and returned as `{ step: "failed" }`.

- [ ] **Step 1: Write failing tests** (auth-js and `fetch` mocked):
  - mapper: `identify_maps_to_email`, `password_challenge_maps_to_password`, `email_challenge_maps_to_code`, `wrong_password_maps_to_invalid_password`, `wrong_code_maps_to_invalid_code`, `expired_code_maps_to_code_expired`, `locked_account_maps_to_locked`, `unknown_remediation_maps_to_failed`.
  - transport: `staff_email_returns_staff_without_calling_auth_js`, `password_then_code_completes_with_bff_and_returns_done`, `completion_sends_interaction_code_and_verifier_never_tokens`, `network_error_maps_to_failed`, `resumes_code_step_after_reload`, `cancel_clears_saved_transaction`, `password_is_not_stored_after_submit`.
- [ ] **Step 2: Run** `pnpm --filter web-customer test idx` -> FAIL.
- [ ] **Step 3: Implement** the signatures above; replace the Task 2 stubs.
- [ ] **Step 4: Run** `pnpm --filter web-customer test`, `pnpm typecheck`, `pnpm lint` -> PASS. Then smoke by hand against the dev org with `VITE_SIGNIN_TRANSPORT=okta_js`: email -> password -> code lands signed in.
- [ ] **Step 5: Commit** `feat(web-customer): okta-auth-js password and email code sign-in`.

---

### Task 4: Passkey sign-in (skip if Task 0 S4 failed)

**Files:**
- Modify: `apps/web-customer/src/services/signin/{idxStepMapper.ts,oktaIdxTransport.ts}`
- Test: same two test files from Task 3

**Interfaces:**
- Consumes: `getPasskey(options)` from `apps/web-customer/src/lib/webauthn.ts`; the S4 findings (challenge location and the credential field names and encoding auth-js needs back).
- Produces: `idxPasskeyOptions(): Promise<SigninStepResponse>` (`step: "passkey"`, `passkeyOptions` in the shape `getPasskey` already expects, `hasPasskey: true`); `idxPasskeySignin(credential: Record<string, unknown>): Promise<SigninStepResponse>` mapping the `getPasskey` output to the field names from S4; `idxSwitchMethod(method)`; the mapper reports `hasPasskey` from the available authenticators.

- [ ] **Step 1: Failing tests:** `passkey_remediation_maps_to_passkey_step_with_options`, `passkey_assertion_is_translated_to_idx_credentials` (field-by-field using the S4 names), `valid_passkey_completes_via_bff_and_returns_done`, `rejected_assertion_maps_to_passkey_failed`, `user_without_passkey_never_gets_passkey_step`.
- [ ] **Step 2: Run** -> FAIL. **Step 3: Implement.** **Step 4: Run** the full web suite -> PASS. Manual check on a real device with an enrolled passkey.
- [ ] **Step 5: Commit** `feat(web-customer): passkey sign-in through okta-auth-js`.

---

### Task 5: Password reset and forced password change (unlock deferred)

**Files:**
- Modify: `apps/web-customer/src/services/signin/{idxStepMapper.ts,oktaIdxTransport.ts}`, `apps/web-customer/src/services/signinTransport.ts`
- Test: same test files

**Interfaces:**
- Consumes: the S6 findings; existing routes `/forgot-password/sent`, `/reset-password/new`, `/reset-password/done`, `/reset-password/expired`, `/login/locked`.
- Produces: `idxRecoveryStart(email)`, `idxRecoveryPassword(password)`, `idxRecoveryResend()` and mapper entries: recovery challenge -> `reset_sent`; reset-authenticator (new password) during recovery **or during an expired-password sign-in** -> `set_new_password`; recovery success -> `password_updated`; invalid or expired recovery -> `reset_expired`; password-policy failure -> `set_new_password` + `error: "password_policy"` with `failedRules`.

**Out of scope here:** self-service account unlock. Embedded unlock does not use the Account Management policy's recovery authenticators, so McKesson must decide between the hosted page, the Okta Management API (`okta-client` already wraps it) or leaving unlock to the help desk. Until then a locked account shows the existing `/login/locked` screen.

- [ ] **Step 1: Failing tests:** `recovery_start_maps_to_reset_sent`, `new_password_step_maps_to_set_new_password`, `expired_password_during_signin_routes_to_set_new_password`, `policy_failure_returns_failed_rules`, `expired_recovery_maps_to_reset_expired`, `successful_reset_maps_to_password_updated`.
- [ ] **Step 2: Run** -> FAIL. **Step 3: Implement.** **Step 4: Run** the full web suite -> PASS.
- [ ] **Step 5: Commit** `feat(web-customer): okta-auth-js password reset and forced change`.

---

### Task 6: Staff regression and end-to-end check

**Files:**
- Test: `apps/bff-customer/tests/integration/test_signin_okta_js.py` (add), `apps/web-customer/src/services/signin/oktaIdxTransport.test.ts` (add)

- [ ] **Step 1: Add tests:** `staff_signin_unchanged_when_transport_is_okta_js` (BFF: a staff-domain email on `/auth/signin/identify` and `/auth/signin/okta/start` still hands off to `STAFF_SIGNIN_URL`, even when Okta is unreachable); `gateway_transport_still_default` (no `SIGNIN_TRANSPORT` leaves `/auth/signin/*` behaviour and the mock flow identical).
- [ ] **Step 2: Run the gates:** `pnpm verify` -> PASS. Run the staff suites explicitly (`apps/bff-internal`, `packages/python/auth-core`) -> unchanged.
- [ ] **Step 3: Manual end-to-end on the dev org:** customer email -> password -> code -> `/me` returns the linked customer; sign out; repeat with passkey; confirm a staff email still redirects to the staff app.
- [ ] **Step 4: Commit** `test: staff regression and okta_js end-to-end checks`.

---

## Self-Review

- **Coverage:** entry, password, email code, passkey, reset, forced change: Tasks 1-5. Staff untouched: Task 6 and Global Constraints. Unlock: explicitly deferred with the reason. Callback/session/`/me`: reused through `finish_signin`; Task 1 and Task 6 prove it.
- **Requirement trade-off:** the backend holds the attempt, not each step. This is stated in the header and gated in Task 0.
- **Type consistency:** `idxIdentify/idxPassword/...` mirror the `signinTransport` exports; `OktaStartResponse`/`OktaCompleteRequest` names are the same in Tasks 1 and 2; `Step.OKTA_IDX` appears only in Task 1.
- **Open items (need a decision before or during Task 0):** Okta org changes are not applied; whether a stolen interaction code plus verifier in the browser is acceptable (the binding cookie and same-origin check limit it, and a server-held verifier would need auth-js to accept an externally created interaction handle, which Task 0 can also test); unlock policy owner.
