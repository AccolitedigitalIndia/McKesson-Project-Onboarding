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

## Enablement checklist (the single gate for both flags)

The BFF `SIGNIN_TRANSPORT=okta_js` and the web `VITE_SIGNIN_TRANSPORT=okta_js` cover sign-in AND sign-up (the invitation link). Both stay off outside local dev until every box below is ticked.

Spike and live runs

- [ ] Spike S1-S3 pass (table above).
- [ ] Sign-up live-run edge cases observed: link reopened after use, weak password (Okta policy rejection), wrong emailed code, resend, refresh mid-flow. Only the happy password path has been run live.
- [ ] Passkey path run live once a domain exists (see the passkey item). Nothing in the passkey path (enrolment or sign-in) is live-verified today.

Okta configuration

- [ ] Enrollment policy: Email required, Password optional, Passkey optional. The current org has Email + Password required, which blocks passkey-only invitees. Keep Email required: the emailed code is the only thing that stops someone activating another invitee's token.
- [ ] The User Activation email links to `<app>/activate?token=${activationToken}`. A custom template is a paid Okta feature in this org. For production decide between paying for the template, or the invitation service fetching the token from Okta's activate API (no Okta email) and sending its own email. For testing, the token is copied from Okta's link by hand.
- [ ] Passkeys need Okta's RP ID on a domain we control (an Okta custom domain on a parent domain of the app; related origins are only documented for custom domains). Until then passkey enrolment and passkey sign-in cannot be tested on localhost.
- [ ] Okta Trusted Origin is set for the deployed web origin (CORS and redirect).

App wiring

- [ ] Activation (`routes/activate.tsx`) is wired to the transport (password and passkey paths built). Still unwired: the resend and request-invitation screens (`routes/activate.tsx`, `routes/login/not-activated.tsx`) and recovery (`routes/recovery.tsx`) still import `signinApi`, hit the `OktaIdxGateway` placeholder under BFF `okta_js` and show the failed screen. Build them for okta_js or route them to the hosted redirect.
- [ ] With `SESSION_BACKEND=db`, session-core refuses `invited` users until the Okta event hook (asynchronous) flips them to `active`. An invitee who finishes before the event lands gets the failed screen with a reference (stage `not_active`). Before enabling with `db`: an account-ready outcome or a re-check; never activate on sign-in (ADR-0006).
- [ ] A passkey-only invitee can never sign in with `db` until a completion event for that path is handled. Candidate to try: subscribe the hook to `user.lifecycle.activate`, observe it in `okta_event_received` on the next password run, then extend `INVITATION_COMPLETED_EVENT` in `apps/bff-customer/src/app/routes/okta_events.py`.
- [ ] Activation attempts live `SIGNIN_ACTIVATION_TTL_SECONDS` (default 1800) from the link opening; sign-in attempts live `SIGNIN_TRANSACTION_TTL_SECONDS` (default 600). Set them for the real flow.
- [ ] BFF `SIGNIN_TRANSPORT` and web `VITE_SIGNIN_TRANSPORT` are both `okta_js` and match; `VITE_OKTA_ISSUER` equals the BFF's `OKTA_ISSUER`.
- [ ] Deployed CSP `connect-src` in `apps/web-customer/public/staticwebapp.config.json` includes the Okta issuer origin. Today it lists only `'self'` and the API host, so auth-js calls to Okta are blocked by the browser. That file is intentionally NOT changed by this work.
- [ ] Attempts are held in memory: run a single instance, or use sticky sessions, or move to a shared attempt store. Otherwise `/complete` fails with "no attempt" on another instance.
- [ ] DPoP is off (`OKTA_DPOP_ENABLED` not `true`); the BFF refuses to boot with `okta_js` and DPoP on.
- [ ] Unlock decision made: `idx.unlockAccount` (S6) is not built under okta_js; decide whether locked customers self-unlock or go to support.

## Decision

_(fill in after the run)_
