# Change request OKTA-CR-002: staff federation and IdP routing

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
workforce org to McKesson's identity provider.

Okta only proves who the person is. **What a staff member may do is not decided in Okta:**
staff are pre-provisioned in the OnBoard database, matched by their verified email, and
given roles by an administrator in the staff portal. The app does not read a `groups`
claim, so this request no longer asks for groups (an earlier draft did). See
[okta-setup.md](../okta-setup.md) section 5.2.

## Changes requested

1. **Identity provider.** Confirm McKesson's corporate IdP is connected to the
   workforce org (SAML or OIDC).
2. **IdP routing rule.** Route users whose login is on the McKesson email domains
   (TBC: list) to that IdP. The app sends `login_hint`, so the rule can match on it.
3. **Email claims.** The staff app must receive `email` (scope `email`) and
   `email_verified` for the signed-in user. The app matches the person to their staff row
   by verified email; if the ID token has no `email_verified`, it asks `/userinfo`.
4. **Sign-on policy.** The staff app relies on the IdP's MFA. No extra Okta factor.
   _Open: the sign-in flow diagram shows 1.3 as an Okta MFA push (Okta Verify). Confirm
   which is intended before this is submitted._
5. **Redirect URIs.** Confirm `<staff app origin>/auth/callback` per environment, and the
   host as a Trusted Origin (CORS and Redirect).

## Risk and rollback

- The routing rule only affects matching logins. Test in the dev org with a test
  account first.
- Rollback: disable the routing rule. Staff access itself is controlled in the OnBoard
  portal, not in Okta: removing a person's roles there ends their staff access on the
  next request, and a person with no staff row is refused at sign-in.

## Verification (dev org)

1. A McKesson test account entered on the customer sign-in screen reaches McKesson's
   sign-in and returns to the Command Center.
2. A test account that has a staff row but no role lands on the sign-in failure screen (1.10)
   with a support reference that carries the `R01` tag (`MCK-AUTH-R01-nnnnn`), and gets no
   session.
3. A test account with no staff row lands on the sign-in failure screen (1.10) with a
   support reference.
4. A staff member opening a page their roles do not allow gets 403 (1.8).
