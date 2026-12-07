# Change request OKTA-CR-003: activation, passkeys and password recovery

Author: Mehzabeen Malik

| Field        | Value                                                                                                  |
| ------------ | ------------------------------------------------------------------------------------------------------ |
| Requested by | McKesson OnBoard delivery team                                                                         |
| Target       | **Customer Okta org** (TBC: dev first, then test, then prod)                                           |
| Approver     | McKesson Identity & Security (TBC: named approver)                                                     |
| Status       | Draft, not submitted, nothing applied                                                                  |
| Depends on   | OKTA-CR-001 (Interaction Code grant and the sign-in policy)                                            |
| Related      | [docs/okta-setup.md](../okta-setup.md) section 7, [email templates](../okta-email-templates/README.md) |

## Why

Customers activate their accounts (a password, then a passkey, then an emailed code),
sign in with a password or passkey followed by an emailed code, and recover a
forgotten password through the app's own screens. Okta needs the matching
authenticators, policies and email templates.

## Changes requested

1. **FIDO2 (WebAuthn) authenticator.** Enable it for authentication. User verification
   is required. Relying-party ID is the customer app domain (TBC per environment).
2. **App sign-in policy** (adds to OKTA-CR-001). The first factor is **Password or
   WebAuthn**, and the second factor is always **Email**: a passkey does not sign the
   customer in on its own. Okta's "any 2 factor types" rule would accept a passkey
   alone (it counts as possession plus biometric), so the rule needs Email named as
   the required second factor, for example with an authentication method chain
   (Password → Email, WebAuthn → Email). TBC with the Okta team: the exact rule shape.
3. **Enrollment policy.** At activation, require **Password** and **Email**, and offer
   **WebAuthn as optional** (not required). The app enrols them in the order password →
   passkey → email code, and lets the customer skip the passkey only when their device
   cannot create one; with the passkey required, those customers could not finish.
   The app asks for the emailed code once, last, and that code is the only proof the
   person owns the invited inbox. So the password and passkey must not be committed
   (and the user must stay pending) until the Email code is verified: enroll and
   verify the Email authenticator in the same IDX transaction before activation
   completes (TBC with the Okta team: how IDX orders it). If Okta treats the Email
   authenticator as already enrolled at activation, it does not send that code
   (seen live on 2026-11-27), so the policy must make Okta challenge it.
4. **Password policy.** At least 10 characters, one uppercase letter, one number and
   one special character. History, age and lockout settings are TBC.
5. **Self-service password recovery.** Enable it with the **Email** authenticator
   only. Recovery must not reveal whether an account exists (user enumeration
   prevention, as decided under OKTA-CR-001).
6. **Activation token lifetime.** 72 hours (confirmed by the client; the
   wireframe 2.1 said 7 days). Okta's default is 7 days, so this must be changed
   in the org's security settings.
7. **Email templates.** Install User Activation, Forgot Password and Email Factor
   Enrollment from `docs/okta-email-templates/`, with links to the app's
   `/activate` and `/reset-password` screens and a verified sender domain (TBC).
8. **Invitation resend.** Provide a server-side API token, scoped to user lifecycle
   (reactivate with email), for bff-customer's "Resend my invitation". Store it in the
   secret store, never in the repo (TBC: who owns the token).

## Risk and rollback

- Enabling WebAuthn adds a first-factor option and does not remove one; the Email
  second factor still applies. Roll back by removing WebAuthn from the policy rule.
- Template changes are cosmetic and link-only. Roll back by restoring the default
  templates.

## Verification (dev org)

1. A staged test user receives the invitation, opens `/activate?token=…`, creates a
   password, creates a passkey on a supported device, enters the emailed code, and
   lands signed in.
2. A second test user does the same on a device without passkey support: the passkey
   step offers "Continue without a passkey", and activation finishes with a password.
3. Signing in again: the first user chooses passkey or password and then gets an
   emailed code either way; the second user goes straight to the password, then the
   code.
4. Forgot password sends the reset email. The link sets a new password once; a second
   use shows "This reset link has expired".
