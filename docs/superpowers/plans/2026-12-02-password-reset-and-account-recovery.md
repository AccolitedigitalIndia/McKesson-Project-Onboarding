# Password Reset and Account Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A customer who forgot their password gets an Okta reset email, resets it, must pass MFA at the next sign-in, and the Okta account is never left frozen.

**Architecture:** Deployed sign-in runs `SIGNIN_TRANSPORT=okta_js` (the browser drives Okta with okta-auth-js; the BFF only starts and finishes). Recovery today always goes through the BFF `OktaIdxGateway`, whose recovery methods raise `OktaIdxNotImplementedError`, so recovery is broken in any real deployment (`signinTransport.ts` has no recovery switch). This plan adds an `okta_js` recovery path in the same style: the browser runs Okta's `recoverPassword` flow; the BFF opens a server-side attempt (`/start`) and closes it (`/finish`), where it checks the account state through the invitation service (which holds the Okta Management API credentials) and ends the user's sessions. Okta, not the app, sends the email and owns the second factor.

**Tech Stack:** FastAPI (bff-customer, invitation-service), `okta-client` package, okta-auth-js 8 in web-customer, Vitest, pytest.

**Spec:** The two acceptance criteria from the user's message (2026-12-02), plus `docs/change-requests/okta-cr-003-activation-passkeys-recovery.md` and `docs/okta-setup.md` section 7.3. No separate design doc exists.

## Global Constraints

- Recovery email is sent by Okta (Forgot Password template, `docs/okta-email-templates/forgot-password.html`), never by the app.
- MFA after a reset: the app policy is Password + Email code (`docs/okta-setup.md` section 3.2). The reset must NOT sign the user in; the IDX transaction is discarded and the user signs in again.
- Never log passwords, codes, tokens, emails, or the Okta user id with an email (ADR-0005). Log `email_fingerprint`, `outcome`, `duration_ms`.
- Event names are `snake_case` noun + past-tense verb. No `print`, no raw `logging`.
- `start` answers identically for known and unknown accounts in generic enumeration mode; in `EXPLICIT` mode follow the existing `okta_js_router.start` behaviour.
- Staff-domain addresses are redirected to the staff app, exactly as `okta_js_router.start` does.
- Shared types come from `@lasso/api-types` (Zod) and `lasso-schemas` (Pydantic); no hardcoded API paths in components.
- Python 3.11+, ruff; TypeScript strict.

## Open decisions (confirm before Task 3)

1. **Code or link.** Okta IDX magic links only continue in the browser that started the attempt. This plan uses the **emailed code** (consistent with activation's one-code design). The existing link screens (3.7 to 3.9) stay for the `gateway` transport. Task 1 confirms Okta's email actually carries a code.
2. **Where the status check lives.** The BFF has no Okta Management API client; the invitation service does. This plan adds an internal route there. Alternative: give the BFF its own client (duplicates credentials).

## Review Focus

- Someone starts a reset for a victim's email, then calls `/finish` to log the victim out: sessions must end only if Okta's `passwordChanged` is later than the attempt start.
- Browser closes between the emailed code and the new password: the account must not stay in Okta `RECOVERY`; the doc and the check must say what happens.
- Account is `STAGED` or `PROVISIONED` (invited, not activated): reset must not push it into a frozen state.
- Account is `LOCKED_OUT`: a successful reset unlocks it.
- Staff-domain address on the customer reset screen: goes to the staff app, not Okta.

---

### Task 1: Okta prerequisites and a real-org verification script

Do this first: it answers open decision 1 and is the only place criterion 2 can be proven.

**Files:**
- Create: `docs/recovery-verification.md`
- Modify: `docs/okta-setup.md` (section 7.3)

**Interfaces:**
- Produces: a checked-off result table that Tasks 3 and 5 rely on (code vs link; Okta user status after each step).

- [ ] **Step 1: Write `docs/recovery-verification.md`** with the Okta admin settings needed (Password authenticator recovery enabled with Email; app sign-in policy Password + Email; Forgot Password template includes `${oneTimePassword}`) and a table to fill in: for each starting status (`ACTIVE`, `LOCKED_OUT`, `STAGED`, `PROVISIONED`) and each stopping point (email requested, code entered, password set, tab closed mid-way), the Okta user `status` read from the admin console or `GET /api/v1/users/{id}`.
- [ ] **Step 2: Run it against the real customer org** with a throwaway user. Fill in the table.
- [ ] **Step 3: Update `docs/okta-setup.md` 7.3** with the confirmed email content and any status that ends non-`ACTIVE`.
- [ ] **Step 4: Commit** `docs: verify Okta password recovery behaviour`.

### Task 2: Shared recovery contract

**Files:**
- Modify: `packages/js/api-types/src/api.ts:64-65` (add `recoveryOktaStart: "/auth/recovery/okta/start"`, `recoveryOktaFinish: "/auth/recovery/okta/finish"`)
- Modify: `packages/python/schemas/src/shared_api/schemas.py` (reuse `OktaStartRequest` and `OktaStartResponse`; add no new models unless Task 1 shows a field is needed)
- Modify: `apps/bff-customer/src/app/signin/transactions.py:30` (add `Step.OKTA_IDX_RECOVERY = "okta_idx_recovery"`)
- Test: `scripts/codegen` drift check via `pnpm check`

**Interfaces:**
- Produces: `API_PATHS.recoveryOktaStart`, `API_PATHS.recoveryOktaFinish`, `Step.OKTA_IDX_RECOVERY`.

- [ ] **Step 1: Add the two path constants and the `Step` member.**
- [ ] **Step 2: Run** `pnpm typecheck && pnpm test` (Expected: PASS, no drift).
- [ ] **Step 3: Commit** `feat(api-types): okta_js recovery paths`.

### Task 3: Invitation-service account-state check

**Files:**
- Modify: `packages/python/okta-client/src/okta_client/users_api.py:298` (`get_user` also returns `password_changed: str | None` from `passwordChanged`)
- Modify: `services/invitation-service/src/app/routes/invitations.py` (new `POST /invitationService/recovery-state`, same API-key auth as `resend`)
- Test: `packages/python/okta-client/tests/test_users_api.py`, `services/invitation-service/tests/unit/test_recovery_state.py`

**Interfaces:**
- Produces: request `{"email": str}`; response `{"status": str, "password_changed": str | None, "sub": str}` (404 if no such user). `sub` is the Okta user id, used by the BFF to end sessions.

- [ ] **Step 1: Write failing tests:** `test_get_user_returns_password_changed`; `test_recovery_state_returns_status_and_sub`; `test_recovery_state_404_for_unknown_user`; `test_recovery_state_requires_api_key` (401 without `X-API-Key`).
- [ ] **Step 2: Run** `pytest packages/python/okta-client services/invitation-service -v` (Expected: FAIL).
- [ ] **Step 3: Implement** the client change and the route; log `recovery_state_checked` with `outcome` and `duration_ms`, never the email.
- [ ] **Step 4: Run the same command** (Expected: PASS).
- [ ] **Step 5: Commit** `feat(invitation-service): recovery account-state check`.

### Task 4: BFF okta_js recovery routes

**Files:**
- Create: `apps/bff-customer/src/app/signin/okta_js_recovery_router.py`
- Create: `apps/bff-customer/src/app/signin/recovery_state_client.py` (mirrors `invitation_client.py`)
- Modify: `apps/bff-customer/src/app/signin/__init__.py:71` (include the router when `cfg.transport == "okta_js"`)
- Test: `apps/bff-customer/tests/integration/test_signin_okta_js_recovery.py`

**Interfaces:**
- Consumes: Task 3 route; `Step.OKTA_IDX_RECOVERY`; `store.delete_for_sub(sub)`; `signin.may_email`; `config.is_staff_email`; `staff_redirect_target`.
- Produces:
  - `POST /auth/recovery/okta/start` (body `OktaStartRequest`) returns `OktaStartResponse` (`step` is `"idx"` with `state`, `"staff"`, or `"not_found"` in EXPLICIT mode for a non-active account).
  - `POST /auth/recovery/okta/finish` (no body, uses the attempt cookie) returns `SigninStepResponse`: `PASSWORD_UPDATED`, or the failed screen if Okta's `passwordChanged` is not later than the attempt's `created_at`.
  - `async def get_recovery_state(config: SigninConfig, email: str) -> RecoveryState | None` in `recovery_state_client.py` (`RecoveryState(status: str, password_changed: datetime | None, sub: str)`).

- [ ] **Step 1: Write failing tests:** `test_start_returns_state_and_sets_cookie`; `test_start_redirects_staff_email`; `test_start_for_non_active_account_in_explicit_mode_is_not_found`; `test_finish_ends_sessions_when_password_changed_after_start`; `test_finish_does_not_end_sessions_when_password_unchanged` (the victim case); `test_finish_without_attempt_is_failed_screen`; `test_finish_logs_warning_when_status_not_active` (assert event `recovery_account_state_unexpected` with `okta_status` field, no email in log).
- [ ] **Step 2: Run** `pytest apps/bff-customer/tests/integration/test_signin_okta_js_recovery.py -v` (Expected: FAIL).
- [ ] **Step 3: Implement** both routes with `csrf`, `limiter.limit("5/minute")` on start and `"10/minute"` on finish, and `audit("recovery_requested" | "recovery_password_reset", ...)` as `recovery_router.py` does. `finish` deletes the attempt in every outcome.
- [ ] **Step 4: Run the same command, then** `pnpm lint:python` (Expected: PASS).
- [ ] **Step 5: Commit** `feat(bff-customer): okta_js password recovery routes`.

### Task 5: Browser recovery transport

**Files:**
- Modify: `apps/web-customer/src/services/signin/oktaIdxTransport.ts` (add recovery functions)
- Modify: `apps/web-customer/src/services/signin/idxStepMapper.ts` (map Okta's recovery remediations to `reset_sent`, `set_new_password`, `password_updated`)
- Modify: `apps/web-customer/src/services/signinTransport.ts` (add the recovery switch)
- Modify: `apps/web-customer/src/routes/recovery.tsx` (use the transport; add the code entry on 3.7 when `okta_js`)
- Test: `apps/web-customer/src/services/signin/__tests__/oktaIdxRecovery.test.ts`, `apps/web-customer/src/routes/__tests__/recovery.okta.test.tsx`

**Interfaces:**
- Consumes: Task 4 routes via `API_PATHS`.
- Produces (all return `Promise<SigninStepResponse>`): `idxRecoveryStart(email: string)`, `idxRecoveryCode(code: string)`, `idxRecoveryResend()`, `idxRecoveryPassword(password: string)`; transport wrappers `postRecoveryStart`, `postRecoveryCode`, `postRecoveryResend`, `postRecoveryPassword` in `signinTransport.ts` (replacing the direct `signinApi` imports in `recovery.tsx`).

- [ ] **Step 1: Write failing tests:** `idxRecoveryStart calls BFF start then client.idx.recoverPassword and returns reset_sent`; `idxRecoveryStart redirects when the BFF says staff`; `idxRecoveryPassword on success calls BFF finish and does not request tokens` (assert the interaction code is never redeemed, so no sign-in happens and MFA applies on the next sign-in); `idxRecoveryPassword maps a policy rejection to error password_policy with failed_rules`; `an expired code maps to reset_expired`.
- [ ] **Step 2: Run** `pnpm --filter web-customer test` (Expected: FAIL).
- [ ] **Step 3: Implement.** Use `client.idx.recoverPassword({ username })`, then `proceed` with the email authenticator, `verificationCode`, then `password`. Reuse the `guarded`, `settle` and `NO_TOKENS` helpers. On the reset remediation succeeding, call `client.idx.clearTransactionMeta()`, then BFF `finish`.
- [ ] **Step 4: Run** `pnpm --filter web-customer test && pnpm typecheck && pnpm lint` (Expected: PASS).
- [ ] **Step 5: Commit** `feat(web-customer): okta_js password recovery`.

### Task 6: Prove both criteria and update the docs

**Files:**
- Modify: `docs/recovery-verification.md`, `docs/okta-setup.md` (7.3), `docs/traceability.md` (Phase 3 recovery rows)
- Modify: `apps/bff-customer/src/app/signin/okta_idx_gateway.py` (docstring: recovery is served by the `okta_js` transport, not this class)

- [ ] **Step 1: Run** `pnpm verify` (Expected: PASS).
- [ ] **Step 2: Deploy to the dev environment and rerun the Task 1 table end to end** on the new code. Criterion 1 passes when Okta's email arrives and the first sign-in after the reset asks for the emailed code. Criterion 2 passes when every row ends `ACTIVE` (or the doc names the exception).
- [ ] **Step 3: Update the traceability rows** with the new files and test names.
- [ ] **Step 4: Commit** `docs: record password recovery verification`.

---

## Self-review

- **Coverage:** Criterion 1 (Okta sends the email; MFA after reset) is covered by Tasks 1, 5 and 6: the transaction is discarded so the next sign-in enforces Password + Email. Criterion 2 (no frozen account) is covered by the Task 1 table, the `recovery_account_state_unexpected` warning in Task 4, and the Task 6 rerun. No Okta Management API call can *prevent* a freeze: it can only detect one. If Task 1 finds that `STAGED` or `PROVISIONED` users freeze, add a task to block those in `start`.
- **Not testable offline:** Okta's real behaviour. Everything automated here uses mocks; only Tasks 1 and 6 touch real Okta.
- **Type consistency:** `RecoveryState`, `Step.OKTA_IDX_RECOVERY`, the two `API_PATHS` keys and the four `idxRecovery*` names are used identically across tasks.
