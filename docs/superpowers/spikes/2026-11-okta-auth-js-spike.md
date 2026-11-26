# okta-auth-js spike (Task 0): findings and decision

**Status: NOT RUN.** This needs a person with access to the dev Okta org. Agents cannot run it: it needs admin-applied Okta changes and a real sign-in with real credentials.

## Prerequisites (Okta admin, OKTA-CR-001 / OKTA-CR-003, not applied today)

- [ ] Interaction Code grant enabled on the customer app and in the org ("Embedded widget sign-in support")
- [ ] The web origin (e.g. `http://localhost:5173`) added as a Trusted Origin (CORS and redirect)
- [ ] App sign-in policy: Password + Another factor, Email only; Email not allowed as a first factor
- [ ] Passkey (FIDO2 WebAuthn) authenticator enabled and a test user with a passkey (for S4)

## Questions

| # | Question | Result | Evidence (calls, remediation names, request shapes) |
|---|---|---|---|
| S1 | A browser using the confidential Web app's `clientId` completes `idx.start` -> identify -> password -> email code and gets an `interactionCode` with `exchangeCodeForTokens: false` | | |
| S2 | Server-side `POST {issuer}/v1/token` (`grant_type=interaction_code`, code, verifier, client id + secret, form-encoded) returns tokens and the ID token verifies with `verify_oidc_token` | | |
| S3 | The sequence works only with the Password + Email policy | | |
| S4 | Passkey: remediation returned, where the WebAuthn challenge appears, and the exact field names and encoding auth-js needs back (compare `getPasskey` output in `apps/web-customer/src/lib/webauthn.ts`) | | |
| S5 | The Okta System Log shows the browser's real IP | | |
| S6 | Remediation names for `idx.recoverPassword`, expired or admin-reset password during sign-in, and `idx.unlockAccount` (incl. which authenticators unlock offers) | | |
| S7 | auth-js version to pin (8.x is step mode: `idx.proceed({ step })`) | | |

## Decision gate

- S1, S2, S3 pass: continue to the Task 3+ validation.
- Any of S1-S3 fails: stop; use the Okta-hosted redirect (`/auth/login`) for all sign-in and drop the okta-auth-js plan.
- S4 fails: skip Task 4; send passkey users to the hosted redirect.

## Decision

_(fill in after the run)_
