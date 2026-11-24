# Change request OKTA-CR-001: customer sign-in order and Interaction Code

Author: Mehzabeen Malik

| Field        | Value                                                                           |
| ------------ | ------------------------------------------------------------------------------- |
| Requested by | McKesson OnBoard delivery team                                                  |
| Target       | **Customer Okta org** (TBC: which environment first: dev, then test, then prod) |
| Approver     | McKesson Identity & Security (TBC: named approver)                              |
| Status       | Draft, not submitted, nothing applied                                           |
| Related      | [docs/okta-setup.md](../okta-setup.md), [docs/audit.md](../audit.md) section B  |

## Why

Customers are sometimes asked for an emailed code before their password. The app
doesn't choose factors, so the Okta policy is the cause (audit, section B). The agreed
sign-in is **email → password → emailed 6-digit code**. The app's new sign-in screens
also need the Interaction Code grant to talk to Okta directly.

## Changes requested

1. **Authenticators.** Confirm Password is enabled for authentication. Confirm Email
   is enabled for authentication and recovery, with a 6-digit code.
2. **App sign-in policy** for the OnBoard customer app: "Password + Another factor",
   additional factor **Email only**, no password-optional methods. Assign only this app.
3. **Global session policy.** Email must not be allowed as a first factor for users
   who reach this app.
4. **App integration.** Add the **Interaction Code** grant type to the existing
   OnBoard customer Web app.
5. **Authorization server.** In the access policy rule for this client, allow the
   Interaction Code grant.
6. **Org setting.** Enable _Embedded widget sign-in support → Interaction Code_.
7. **Decisions only (no change yet).** User enumeration prevention on or off, and the
   lockout threshold and duration. These decide `SIGNIN_ENUMERATION_MODE` in the app.

## Risk and rollback

- Changes 2–3 affect only users of the assigned app. Before changing prod, test in the
  dev org with a test user that has both Password and Email enrolled.
- Rollback: reassign the app to its previous policy, then remove the Interaction Code
  grant (changes 4–6). The Okta-hosted redirect login keeps working throughout.

## Verification (after the change, in the dev org)

1. Sign in through the Okta-hosted page. Okta must ask for the password before any code.
2. Try the code first: there must be no "email me a code" option before the password.
3. After the backend team builds the IDX gateway, run the bff-customer sign-in tests
   against the dev org.
