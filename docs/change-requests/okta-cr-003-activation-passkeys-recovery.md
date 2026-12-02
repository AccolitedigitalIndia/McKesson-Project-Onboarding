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

Customers activate their accounts, choose a passkey or a password, and recover a
forgotten password through the app's own screens. Okta needs the matching
authenticators, policies and email templates.

## Changes requested

1. **FIDO2 (WebAuthn) authenticator.** Enable it for authentication. User verification
   is required. Relying-party ID is the customer app domain (TBC per environment).
2. **App sign-in policy** (adds to OKTA-CR-001). Allow **WebAuthn** as a complete
   sign-in, in addition to Password + Email.
3. **Enrollment policy.** At activation, require either WebAuthn + Email, or Password +
   Email. The app asks for the emailed code once, after the passkey or password is
   created, and that code is the only proof the person owns the invited inbox. So the
   passkey or password must not be committed (and the user must stay pending) until the
   Email code is verified: enroll and verify the Email authenticator in the same IDX
   transaction before activation completes (TBC with the Okta team: how IDX orders it).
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

- Enabling WebAuthn adds a sign-in option and does not remove one. Roll back by
  removing WebAuthn from the policy rule.
- Template changes are cosmetic and link-only. Roll back by restoring the default
  templates.

## Verification (dev org)

1. A staged test user receives the invitation, opens `/activate?token=…`, verifies the
   code, creates a passkey on a supported device, and lands signed in.
2. A second test user completes the password path, including the emailed second step.
3. Forgot password sends the reset email. The link sets a new password once; a second
   use shows "This reset link has expired".
