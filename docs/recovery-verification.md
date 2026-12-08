# Password recovery: Okta prerequisites and verification

Applies to `SIGNIN_TRANSPORT=okta_js` (the browser drives Okta; see
[okta-setup.md](okta-setup.md) section 7.3). Nothing here has been run yet: the result
table is blank and must be filled in against the real customer org with a throwaway user.

## Acceptance criteria

1. A customer who forgot their password requests a reset, **Okta** sends the email, and
   **MFA is required after the reset**.
2. Using the forgot-password flow never leaves the Okta account in a frozen state.

## Okta settings needed (admin)

| Setting                                                 | Value                                                                                                      |
| ------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| Password authenticator, recovery                        | Enabled, with **Email** as the recovery authenticator                                                      |
| App sign-in policy (customer app)                       | Password + Email code, as in okta-setup.md section 3.2. This is what makes MFA apply after a reset.        |
| Forgot Password email template                          | Carries the one-time code (`${oneTimePassword}`). The app's okta_js flow asks for the code, not a link.    |
| Interaction Code grant on the customer app              | Enabled (already required for sign-in)                                                                     |

How MFA applies: the app never signs the user in after a reset. The Okta transaction is
discarded, sessions end, and the next sign-in asks for the password and the emailed code.

## How to verify

Use a throwaway customer user. For each starting status and stopping point below, read the
user's Okta `status` (admin console, or `GET /api/v1/users/{id}`) and write it in the cell.
"OK" means `ACTIVE` and the user can still sign in with the old or new password as expected.

| Start status  | Email requested | Code entered | Password set | Tab closed mid-way |
| ------------- | --------------- | ------------ | ------------ | ------------------ |
| `ACTIVE`      |                 |              |              |                    |
| `LOCKED_OUT`  |                 |              |              |                    |
| `STAGED`      |                 |              |              |                    |
| `PROVISIONED` |                 |              |              |                    |

Also record:

- [ ] The Forgot Password email arrived from Okta and contains a code (criterion 1, decision "code or link").
- [ ] After "Password updated", the first sign-in asked for the emailed code (criterion 1, MFA).
- [ ] Every cell above ends `ACTIVE`, or the exception is written next to it (criterion 2).

- [ ] The first sign-in after the reset asks for the emailed code even if the browser still holds an
      Okta session from the reset (the app sign-on policy must re-authenticate on every sign-in).
      If it does not, the app must end the Okta session after a reset (`closeSession()`).

The BFF logs `recovery_account_state_unexpected` (with `okta_status`) and shows the failed screen
when a **finished** reset leaves the account non-`ACTIVE` (for example `LOCKED_OUT`); the user's
sessions still end. It cannot prevent a frozen account, and it cannot see an **abandoned** reset
(tab closed after the code, before the new password): that case is only covered by the
"Tab closed mid-way" column above, so fill it in.

Known gap: with `SESSION_BACKEND=db` the BFF's `/finish` cannot end sessions (the store it holds is
not the database one); the older link flow has the same limit. Use the in-memory backend, or add an
"end sessions for this user" method to the session backend, before relying on it.
