# okta-auth-js spike (Task 0): findings and decision

**Status: NOT RUN.** This needs a person with access to the dev Okta org. Agents cannot run it: it needs admin-applied Okta changes and a real sign-in with real credentials.

## Prerequisites (Okta admin, OKTA-CR-001 / OKTA-CR-003, not applied today)

- [ ] Interaction Code grant enabled on the customer app and in the org ("Embedded widget sign-in support")
- [ ] The web origin (e.g. `http://localhost:5173`) added as a Trusted Origin (CORS and redirect)
- [ ] App sign-in policy: Password + Another factor, Email only; Email not allowed as a first factor
- [ ] Passkey (FIDO2 WebAuthn) authenticator enabled and a test user with a passkey (for S4)

## Questions

| #   | Question                                                                                                                                                                                                | Result | Evidence (calls, remediation names, request shapes) |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ | --------------------------------------------------- |
| S1  | A browser using the confidential Web app's `clientId` completes `idx.start` -> identify -> password -> email code and gets an `interactionCode` with `exchangeCodeForTokens: false`                     |        |                                                     |
| S2  | Server-side `POST {issuer}/v1/token` (`grant_type=interaction_code`, code, verifier, client id + secret, form-encoded) returns tokens and the ID token verifies with `verify_oidc_token`                |        |                                                     |
| S3  | The sequence works only with the Password + Email policy                                                                                                                                                |        |                                                     |
| S4  | Passkey: remediation returned, where the WebAuthn challenge appears, and the exact field names and encoding auth-js needs back (compare `getPasskey` output in `apps/web-customer/src/lib/webauthn.ts`) |        |                                                     |
| S5  | The Okta System Log shows the browser's real IP                                                                                                                                                         |        |                                                     |
| S6  | Remediation names for `idx.recoverPassword`, expired or admin-reset password during sign-in, and `idx.unlockAccount` (incl. which authenticators unlock offers)                                         |        |                                                     |
| S7  | auth-js version to pin (8.x is step mode: `idx.proceed({ step })`)                                                                                                                                      |        |                                                     |

## Findings from the live run (2026-11-26)

Partial run against the dev org with a customer test user. S1-S3 are NOT yet passed.

- (a) Browser calls to `/v1/interact` failed on CORS until `http://localhost:5173` was added as a Trusted Origin.
- (b) With the Trusted Origin in place, interact, introspect, identify and the password answer all returned 200 for a customer user.
- (c) After the password, Okta's first remediation is `authenticator-verification-data` (confirm the email method; `methodType` option `email`, `relatesTo` the current enrollment) and the second is `select-authenticator-authenticate` (offering only Email). The email enrollment (`key: okta_email`, `type: email`, masked `profile.email`, a `resend` action) is in `currentAuthenticatorEnrollment`. The web adapter now answers `authenticator-verification-data` with `methodType: email` automatically.
- (d) The guessed message keys in `IDX_MESSAGE_KEYS` (`apps/web-customer/src/services/signin/idxStepMapper.ts`) are still unconfirmed.
- (e) The rest of S1 (the emailed code, the interaction code, the BFF `/auth/signin/okta/complete`) has not been observed yet.
- (f) Activation link run (2026-11-26): opening the invitation link with a real, unused token reached the choose password/passkey screen; no emailed code was asked before the method choice. A made-up token makes Okta's /interact answer 400 (auth-js throws).

## Decision gate

- S1, S2, S3 pass: continue to the Task 3+ validation.
- Any of S1-S3 fails: stop; use the Okta-hosted redirect (`/auth/login`) for all sign-in and drop the okta-auth-js plan.
- S4 fails: skip Task 4; send passkey users to the hosted redirect.

## Enablement checklist (must be complete before either flag is set outside local dev)

The BFF `SIGNIN_TRANSPORT=okta_js` and the web `VITE_SIGNIN_TRANSPORT=okta_js` are UNVALIDATED. Both stay off outside local dev until every item below is done.

- [ ] Spike S1-S3 pass (table above).
- [ ] BFF `SIGNIN_TRANSPORT` and web `VITE_SIGNIN_TRANSPORT` are both `okta_js` and match; `VITE_OKTA_ISSUER` equals the BFF's `OKTA_ISSUER`.
- [ ] Deployed CSP `connect-src` in `apps/web-customer/public/staticwebapp.config.json` includes the Okta issuer origin. Today it lists only `'self'` and the API host, so auth-js calls to Okta are blocked by the browser. That file is intentionally NOT changed by this work.
- [ ] Okta Trusted Origin is set for the deployed web origin (CORS and redirect).
- [ ] Attempts are held in memory: run a single instance, or use sticky sessions, or move to a shared attempt store. Otherwise `/complete` fails with "no attempt" on another instance.
- [ ] Activation (`routes/activate.tsx`), recovery (`routes/recovery.tsx`) and not-activated (`routes/login/not-activated.tsx`) still import `signinApi` and hit the `OktaIdxGateway` placeholder under BFF `okta_js`, so they show the failed screen. Build them for okta_js or route them to the hosted redirect.
- [ ] Passkey-only customers get the failed screen (the step mapper always reports `hasPasskey` false; Tasks 4 and 5 are not built). `okta_js` is not enableable until Task 4, Task 5 and activation are done, or those users are routed to the hosted redirect.
- [ ] DPoP is off (`OKTA_DPOP_ENABLED` not `true`); the BFF refuses to boot with `okta_js` and DPoP on.

## Decision

_(fill in after the run)_
