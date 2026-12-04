# Change request OKTA-CR-002: staff federation, IdP routing and OnBoard groups

Author: Mehzabeen Malik

| Field        | Value                                                         |
| ------------ | ------------------------------------------------------------- |
| Requested by | McKesson OnBoard delivery team                                |
| Target       | **Workforce Okta org** (TBC: dev first, then test, then prod) |
| Approver     | McKesson Identity & Security (TBC: named approver)            |
| Status       | Draft, not submitted, nothing applied                         |
| Related      | [docs/okta-setup.md](../okta-setup.md) sections 5–6           |

## Why

Staff sign in to McKesson OnBoard with their McKesson identity. They enter their email on
the shared sign-in screen, are recognised by email domain, and are sent through the
workforce org to McKesson's identity provider. The app then decides access from Okta
groups (app access, role, per-page role).

## Changes requested

1. **Identity provider.** Confirm McKesson's corporate IdP is connected to the
   workforce org (SAML or OIDC).
2. **IdP routing rule.** Route users whose login is on the McKesson email domains
   (TBC: list) to that IdP. The app sends `login_hint`, so the rule can match on it.
3. **Groups.** Create, or confirm existing groups for (names TBC):
   - `OnBoard-Users`: grants access to the app.
   - `OnBoard-Onboarding-Specialists`: Onboarding Specialist.
   - `OnBoard-Onboarding-Team-Leads`: Onboarding Team Lead.
   - `OnBoard-Sales-Account-Managers`: Sales / Account Manager.
   - `OnBoard-Credit-Underwriting`: Credit / Underwriting.
   - `OnBoard-GPO-Specialists`: GPO Specialist.
   - `OnBoard-MDM-Specialists`: MDM Specialist.
   - `OnBoard-Admins`: Administrator.
4. **Groups claim.** Add a `groups` claim to the ID token for the staff app, filtered
   to the OnBoard groups above.
5. **Sign-on policy.** The staff app relies on the IdP's MFA. No extra Okta factor.
6. **Redirect URIs.** Confirm `<staff app origin>/auth/callback` per environment.

## Risk and rollback

- The routing rule only affects matching logins. Test in the dev org with a test
  account first.
- Rollback: disable the routing rule. Removing the `groups` claim sends every staff
  user to 1.6 (no access): the app fails closed.

## Verification (dev org)

1. A McKesson test account entered on the customer sign-in screen reaches McKesson's
   sign-in, returns to the Command Center, and `/api/access` reports its groups.
2. A test account without `OnBoard-Users` sees 1.6. One with `OnBoard-Users` only
   sees 1.7. A specialist opening Admin settings sees 1.8.
