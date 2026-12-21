# Okta setup for McKesson OnBoard sign-in

Author: Mehzabeen Malik

Status: **Phase 1** (customer sign-in order), **Phase 2** (staff federation, routing,
authorization, session timeout) and **Phase 3** (invitation and activation, passkeys,
password recovery, legal pages). Nothing in this document has been applied
to any Okta tenant: every change below is a request for an Okta administrator (see
[change-requests/okta-cr-001-customer-signin.md](change-requests/okta-cr-001-customer-signin.md)).

Values marked **TBC** are not known yet. They live in configuration (environment
variables), never in code.

## 1. Orgs

| Org                         | Who            | How they sign in                                                                                            |
| --------------------------- | -------------- | ----------------------------------------------------------------------------------------------------------- |
| Customer org (TBC: domain)  | Customer users | The app's own screens: email → password → emailed 6-digit code                                              |
| Workforce org (TBC: domain) | McKesson staff | Federated to McKesson's corporate identity provider. Staff never see our password or code screens (Phase 2) |

Local development uses an Okta Integrator (developer) org, configured in the
git-ignored `.env` files. It is a single org, so it cannot model the two-org split,
and the Interaction Code grant is not assumed to be enabled on it. Until it is, local
development uses the **mock gateway** (`SIGNIN_GATEWAY=mock`), which makes no Okta calls.

## 2. Customer sign-in: the required order

Every customer sign-in must be **email, then password or passkey, then an emailed code**:

1. Email (identifier first).
2. Password or passkey, the first factor. Accounts with a passkey choose between the
   two (3.3); accounts without one go straight to the password (3.1).
3. Email authenticator code (6 digits), the only second factor, after either one.

Two layers enforce this:

- **Okta authentication policy** (the real control, Section 3). Without it Okta may
  offer the email code first, which is the defect reported in the audit
  ([audit.md](audit.md), section B).
- **bff-customer** (`apps/mckesson-onboard-bff-customer/src/app/signin/router.py`). The server only
  accepts a code after the password or passkey was verified in the same attempt, and
  only accepts those after an email. Tests:
  `apps/mckesson-onboard-bff-customer/tests/test_signin_flow.py` and `test_signin_phase3.py`.

## 3. Customer org configuration (requested)

### 3.1 Authenticators

| Authenticator                                     | Setting                                                                                                       |
| ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Password                                          | Enabled. Used for **authentication**.                                                                         |
| Email                                             | Enabled. Used for **authentication and recovery**. Code length 6. Code lifetime TBC (Okta default 5 minutes). |
| Okta Verify, Phone/SMS, Security question, others | Not used for sign-in in this app's policy. Passkeys (WebAuthn) are a first factor (section 7.2).              |

### 3.2 Authentication policy for the OnBoard customer app

Create a dedicated app sign-in policy and assign only the OnBoard customer app to it.

| Rule                          | Value                                                                                      |
| ----------------------------- | ------------------------------------------------------------------------------------------ |
| User must authenticate with   | **Password or WebAuthn, then Email** (see section 7.2)                                     |
| Possession factor constraints | none                                                                                       |
| Additional factor types       | **Email only**                                                                             |
| Authentication methods        | Password or WebAuthn first. Do **not** allow "Email" as a first factor, nor WebAuthn alone |
| Re-authentication frequency   | Every sign-in (TBC with McKesson Identity & Security)                                      |

In the global session policy, make sure Email is **not** permitted as a primary
(first) factor for users who reach this app.

### 3.3 User enumeration

The app supports both behaviours through `SIGNIN_ENUMERATION_MODE`:

- `explicit` (current default, per the designs): an unknown email shows screen 0.2
  "We couldn't find your account".
- `generic`: an unknown email still gets the password screen and then the
  wrong-password message, so the screens never reveal whether an account exists.
  A **locked** account also shows the wrong-password message in this mode, since
  showing 3.5 would prove the account exists. Okta's lockout still protects it.

**McKesson Identity & Security owns this decision (TBC).** In Okta, the matching
setting is _Security → General → User enumeration prevention_. With it on, Okta
itself will not report unknown users, so use `generic` mode to match.

### 3.4 Lockout

Account lockout is Okta's password policy (TBC: threshold and duration). The app shows
screen 3.5 whenever Okta reports a locked account. The mock gateway simulates
lockout after `MOCK_SIGNIN_LOCKOUT_THRESHOLD` wrong passwords (default 5).

### 3.5 App integration (for the custom screens)

| Setting                                 | Value                                                                             |
| --------------------------------------- | --------------------------------------------------------------------------------- |
| Application type                        | Web (confidential client), the same app bff-customer already uses                 |
| Grant types                             | Authorization Code (existing) **+ Interaction Code** (new)                        |
| Sign-in redirect URI                    | `<web origin>/auth/callback` (existing)                                           |
| Authorization server access policy rule | Allow the **Interaction Code** grant for this client                              |
| Org setting                             | _Settings → Account → Embedded widget sign-in support → Interaction Code_ enabled |

## 4. Backend work that remains (placeholders)

`apps/mckesson-onboard-bff-customer/src/app/signin/okta_idx_gateway.py` is a **placeholder**. Its
docstring gives the IDX call sequence: interact, introspect, identify, challenge/answer
for the password, select Email, challenge/answer for the code, then token exchange with
`grant_type=interaction_code`. It also notes that ID tokens are verified with
`auth_core.oidc.verify_oidc_token`. Until it is written, `SIGNIN_GATEWAY=okta` leaves
`/auth/signin/*` answering 503 for customers, so the screens show the 3.14 failure page. Staff
emails still work: domain discovery hands them to the staff app before the gateway is needed. The
Okta-hosted redirect login (`/auth/login`) is unaffected.

### Known limits (for the backend team)

- Rate limits are per client IP. There is no per-account throttle in the BFF, so
  distributed guessing relies on Okta's lockout policy, which is the real control.
- Sign-in attempts (the transaction between the email and the session) are in memory: they
  are lost on restart and are not shared across replicas. Swap them for a shared store before
  running more than one instance. Sessions themselves are in the database
  (`onboard.user_session`), so they survive a restart.

## 5. Staff (workforce org), Phase 2

Staff never use the customer password and code screens.

1. On the shared email screen (0.1, in the customer app), an address that belongs to a staff user
   (`onboard.user.user_type` is `internal`) shows 1.1 "Taking you to McKesson sign-in…". The
   `STAFF_EMAIL_DOMAINS` list decides only for an address the database does not know or cannot be
   asked about; in generic enumeration mode the database never says "staff" on its own for a domain
   outside that list, so an anonymous caller cannot learn that an address is a staff member's. When
   the customer sign-in finishes, an internal user is refused whatever the mode (`staff_identity`),
   so a staff member on an unlisted domain never gets a customer session.
   Known limit: a customer contact whose address is on a listed staff domain gets the customer
   sign-in, while an unknown or staff address on that domain goes to the staff app, so in generic
   mode those contacts can be told apart from other addresses (sign-in start and recovery start
   alike). A follow-up ticket covers it (PR 120).
2. The browser goes to the staff app's `/auth/login?login_hint=<email>` (bff-internal).
3. bff-internal starts the Okta authorization code flow (PKCE, state, nonce)
   against the **workforce app**, forwarding `login_hint`. (In production the workforce
   app is in its own org. In dev and QA it is a second app in the same org.)
4. An Okta **IdP routing rule** sends the user to McKesson's corporate identity
   provider. McKesson's password and MFA apply there.
   _Open: the sign-in flow diagram shows 1.3 as an Okta MFA push (Okta Verify), which
   disagrees with "MFA is McKesson's" in 5.1. Confirm which with McKesson._
5. Okta returns to `/auth/callback`. bff-internal verifies the ID token, matches the
   person to their staff row by **verified email** (ID token, else `/userinfo`), loads
   their permissions from the database and creates the session (`onboard.user_session`,
   cookie `bff_internal_session`). It then lands on 1.4 "Setting up your workspace…" and
   the Command Center (1.5). A person with no role yet gets no session and is refused like any other failure
   (the failure page with a reference, `MCK-AUTH-R01-nnnnn`; there is no separate page).
6. Any callback failure (IdP error, bad state, token or ID-token problem) lands on
   1.10 with a support reference. So does a sign-in that matches no staff row, or a
   staff row that is not active. The reason is logged against that reference; the
   browser never sees it.
7. `/auth/login` sets a short-lived HttpOnly cookie, and the callback is only
   accepted in the browser that holds it. A callback link opened in another
   browser lands on 1.10 (login CSRF protection).
8. Roles are never read from the token. Permissions are read from the database on
   every request, so a role added or removed in the portal applies on the next
   request, and a person who loses every role loses staff access on the next request,
   not at the end of the session. Only the Okta refresh token is kept (encrypted), and
   only for staff.

### 5.1 Workforce org configuration (requested, see OKTA-CR-002)

| Setting            | Value                                                                                                                 |
| ------------------ | --------------------------------------------------------------------------------------------------------------------- |
| Identity provider  | McKesson corporate IdP (SAML or OIDC; TBC)                                                                            |
| IdP routing rule   | Users whose login matches the McKesson domains → McKesson IdP                                                         |
| App integration    | Existing staff Web app (bff-internal), Authorization Code + PKCE                                                      |
| Email              | The staff app must receive `email` (scope `email`) and `email_verified`; staff are matched by it                      |
| Groups claim       | **Not used.** The code ignores token groups for staff access and roles (see 5.2)                                      |
| App sign-on policy | Defer to the IdP's MFA. Do not add an Okta second factor (decision: staff MFA is McKesson's; see the open point in 5) |

### 5.2 Authorization layers (bff-internal)

Staff access is decided in the database, not in Okta (ADR-0006, ADR-0007). Staff are
**pre-provisioned**: bff-internal never creates a staff row at sign-in. An administrator
(`roles.manage`) gives each person roles in the staff portal.

| Layer      | Rule                                                                                   | Screen         |
| ---------- | -------------------------------------------------------------------------------------- | -------------- |
| Sign-in    | An active internal user with this verified email exists. Otherwise no session.         | 1.10           |
| Role       | The person holds at least one permission through a portal role. Otherwise no session.  | 1.10           |
| Page / API | Every route declares the permission it needs; permission codes are read on every call. | 1.8 (HTTP 403) |

Okta only proves who the person is (and the email). It carries no staff account type, no
role and no group that the app reads. `INTERNAL_GROUPS` still exists in `auth-core` but
only matters for a Bearer-token caller of bff-customer, never for a staff cookie session.

## 6. Session timeout (both apps), Phase 2

- Server-side idle timeout `SESSION_IDLE_SECONDS` (default 1800) and absolute timeout
  `SESSION_ABSOLUTE_SECONDS` (default 28800).
- `GET /auth/session` returns the seconds left and does **not** count as activity.
  `POST /auth/session/extend` (same-origin) does count.
- While the user is active, the web app extends the session at most once a minute.
- `SESSION_WARNING_SECONDS` before the idle timeout, the 1.9a warning shows a countdown. Unset, it
  is a fifth of the idle timeout, at most 300: 60 s with the db backend's 300 s idle timeout, and
  300 s with the in-memory login's 1800 s (`SESSION_IDLE_SECONDS`). Activity alone no longer extends the session; the user must choose
  "Stay logged in".
- At zero the session is ended and the user lands on 1.9b "You've been signed out"
  (in the customer app, for both apps).

## 7. Customer activation, passkeys and recovery (Phase 3)

All of these run through the app's own screens. The app drives Okta through the
IDX placeholder (`okta_idx_gateway.py`, see its docstring for the calls); locally,
the mock gateway stands in. Requested Okta changes are in
[OKTA-CR-003](change-requests/okta-cr-003-activation-passkeys-recovery.md).

### 7.1 Invitation and activation (2.x)

1. An Okta admin (or McKesson's provisioning) creates the user as **staged/pending**.
   Okta then sends the **User Activation** email ([template](okta-email-templates/user-activation.html)),
   whose link opens `<customer app>/activate?token=…`.
2. The app strips the token from the address bar and sends it once to
   `POST /auth/activation/start`, which checks the link and sends nothing.
3. The steps run in a fixed order, enforced by the server:
   - The Log In screen (0.1) with the invited email filled in and locked. Continue
     (`POST /auth/activation/continue`) goes on to step 1. The response carries the
     full email for this one step only; every other step sends it masked.
   - Step 1 of 3: create a password (2.8, `POST /auth/activation/password`).
   - Step 2 of 3: set up a passkey (2.7, `POST /auth/activation/passkey`; fresh options
     from `POST /auth/activation/passkey/options`). Only when the device or browser
     cannot create one, or creating it failed (2.10), can the customer continue
     without a passkey (`POST /auth/activation/passkey/skip`); the account then has a
     password only. The server cannot see what the browser supports, so the skip is
     taken on the screen's word and audited (`activation_passkey_skipped`).
   - Step 3 of 3: one emailed 6-digit code (2.9), the only code in activation. It
     proves the person with the link owns the invited inbox, so until it checks out
     the new password and passkey are held, not saved, and the account stays
     pending. It also enrolls the Email authenticator as the second factor used at
     every sign-in. Three wrong codes disable the link (2.4).
4. Activation ends signed in (2.11).
5. An expired or used link shows 2.5. An invitation for someone who already has a
   McKesson account shows 2.2b.
6. Signing in before activating shows 3.16 with "Resend my invitation". In generic
   enumeration mode, a not-yet-activated account looks like a wrong password instead.

### 7.2 Passkeys (WebAuthn)

- The customer org needs the **FIDO2 (WebAuthn)** authenticator enabled. The
  relying-party ID is the customer app's domain (`WEBAUTHN_RP_ID`, TBC).
- The app sign-in policy allows **WebAuthn as a first factor**, an alternative to the
  password. It does **not** replace the emailed code: Email is still required after
  it. Okta's "any 2 factor types" would accept a passkey alone, so the rule must name
  Email as the second factor (OKTA-CR-003, item 2).
- At activation, WebAuthn must be **optional** in the enrollment policy, so customers
  whose device cannot create a passkey can still finish (OKTA-CR-003, item 3).
- Accounts with a passkey start on 3.3, "Choose how to log in" (passkey or password).
  The password screen (3.1) offers "Use a passkey" to those accounts. Accounts without
  a passkey go straight to 3.1. In generic enumeration mode everyone gets 3.3, so the
  screen never reveals whether an account has a passkey.
- With the Okta JS transport (`SIGNIN_TRANSPORT=okta_js`), the browser steers Okta
  into the activation order: from Okta's list of authenticators to enrol it picks the
  password, then the passkey, then the email (`oktaIdxTransport.ts`). It has not yet
  run against a live org with a passkey (Okta's relying-party ID is its own domain,
  so localhost cannot create one).
- "I can't use my sign-in method" (3.11/3.12), `okta_js` transport: the customer signs in with
  the password and the emailed code, then the BFF offers a new passkey instead of starting the
  session. Okta's sign-in flow cannot add a second passkey or remove one, so the BFF does it with
  the Management API (`okta-client`): enrol the new passkey first, then remove every other one and
  audit the removed credential ids. The browser holds no token and no key. The BFF sends no email:
  telling the owner is left to Okta's own notification. **Verified live (2026-12-07):** deleting
  a passkey through the Management API makes Okta email the owner a "security method reset" notice,
  and a second one when the new method is enrolled. Keep the "Authenticator reset notification
  email" (Security > General > Notification and reporting emails) turned on in the org, or the owner
  gets no alert.
  - **Both factors are checked.** `/lost-passkey` is a public route that only marks the attempt.
    The offer is made only when the ID token's `amr` claim lists the password and the emailed code
    (default `pwd` and `email`, set `LOST_PASSKEY_REQUIRED_AMR`, space or comma separated). A token
    with fewer, or no `amr`, signs in normally without the offer and logs
    `okta_idx_replacement_refused`. The defaults were accepted by a real org on 2026-12-07 (password
    plus emailed code gave an offer); the authorization server must return `amr` in the ID token.
  - **Own Okta API service app** (not the sign-in app, not super admin): `OKTA_ADMIN_ORG_URL`,
    `OKTA_ADMIN_CLIENT_ID`, `OKTA_ADMIN_PRIVATE_KEY` (from Key Vault when deployed), optional
    `OKTA_ADMIN_KEY_ID`, `OKTA_ADMIN_SCOPES` (default `okta.users.manage`).
  - **Limit what the app can touch.** `okta.users.manage` covers every user, staff included, and the
    scope cannot be narrowed further. Narrow the app's _admin role_ instead: assign it a **custom
    admin role** (Security > Administrators > Roles) with only the user-and-authenticator
    permissions needed (read users, manage a user's authenticators/factors), applied through a
    **resource set** containing only the customer group, so a bug or a leaked key cannot reach staff
    accounts. Do not give it Super Administrator.
  - **Start-up refuses to run without it.** With `SIGNIN_TRANSPORT=okta_js` and any
    `ENVIRONMENT` other than `local`, the API does not boot unless the three `OKTA_ADMIN_*`
    values are set. To run without the offer on purpose, set `PASSKEY_REPLACEMENT_DISABLED=true`
    (a lost-passkey sign-in then works but skips the new-passkey offer).
  - **One replica only.** Sign-in attempts, including the signed-in login held at 3.12, live in the
    memory of one API process. With more than one replica a request that lands on another one
    loses the held login and the customer signs in again. The held step expires after
    `SIGNIN_REPLACE_PASSKEY_TTL_SECONDS` (default 300, minimum 60), shorter than a whole attempt,
    and its Okta tokens are dropped from memory when it ends, expires or is swept.
  - Run live on 2026-12-07 against the dev org (local BFF, `localhost`, `WEBAUTHN_RP_ID` unset): the
    new passkey was enrolled and activated and the old ones removed. Not yet run on the deployed
    site, where the relying-party ID may differ.

### 7.3 Password recovery (3.6 to 3.10)

- Every request to `POST /auth/recovery/start` gets the same answer (3.7), whether
  or not the account exists.
- Okta sends the **Forgot Password** email ([template](okta-email-templates/forgot-password.html))
  with a link to `<customer app>/reset-password?token=…`.
- The token is exchanged once for a server-side attempt. A used or expired link shows
  3.9.
- A successful reset unlocks the account (3.5 "Reset your password" leads here).
- Accounts that are not activated cannot reset (3.16 says so).

With `SIGNIN_TRANSPORT=okta_js` the browser runs Okta's recovery itself: Okta emails a
**code** (not a link), the customer enters it on 3.7, then sets the password on 3.8. The reset
does not sign the user in, so MFA (Password + emailed code) applies at the next sign-in. The
BFF opens the attempt (`POST /auth/recovery/okta/start`) and closes it
(`POST /auth/recovery/okta/finish`), which ends the user's sessions. What Okta actually sends
and what status the account ends in is **not verified yet**: see
[recovery-verification.md](recovery-verification.md).

### 7.4 Password policy

The screens show, and the mock enforces, the rules from the wireframes: **at least 10
characters, one uppercase letter, one number, one special character**. The Okta
password policy for the customer org must match (TBC: history, age and lockout settings).

### 7.5 Legal links

Terms of Use, Privacy Notice and Do Not Sell My Information open the portal's own pages under
`/legal/` (wireframes 4.1 to 4.4), on the legal page template (Figma 2535:4230). That holds for the
footer before sign-in, the card's legal line and the footer after sign-in. Until McKesson supplies
its copy of the Privacy Notice, that one link opens McKesson's page in a new tab (below). The pages are public; their back link reads "Back to sign
in", or "Back to OnBoard" for someone signed in. Contact Us still opens McKesson's contact page in
a new tab.

The pages' text is not stored in the portal. `GET /legal/<slug>` on bff-customer reads it from a
content source, keeps only simple markup (paragraphs, emphasis, lists, links), and caches it for
`LEGAL_CACHE_SECONDS` (one hour). If a refresh fails it serves the last good copy; with none, the
page shows "not available" and a reference. Each document's source and URL are set per
environment (`LEGAL_<DOC>_URL`, `LEGAL_<DOC>_SOURCE`, `LEGAL_CONTENT_SOURCE`; see
`apps/mckesson-onboard-bff-customer/.env.local`). A CMS or database source is a new class in
`apps/mckesson-onboard-bff-customer/src/app/legal/sources.py`, registered in `service.py`.

- Terms of Use: read from https://www.mckesson.com/utility/terms-of-use/.
- Do Not Sell My Information: McKesson's OneTrust request form
  (https://privacyportal.onetrust.com/webform/599133ba-bafa-4e24-8173-6e59b6c96dab/f081c4ff-0e3b-4d07-a79f-30effc0fc255),
  shown in a frame on the template (the `embed` source). OneTrust renders the form and receives
  the requests. The frame is 1800px tall (`--legal-embed-height`); the site's CSP allows
  `frame-src https://privacyportal.onetrust.com` (`apps/web-customer/public/staticwebapp.config.json`),
  so a form on another host needs that changed too.
- Privacy Notice: from a copy McKesson supplies (the `supplied` source). McKesson.com's page has no
  text in its HTML: OneTrust draws it in the browser for McKesson.com, and the portal may not load
  it without McKesson's approval. Drop the copy into
  `apps/mckesson-onboard-bff-customer/src/app/legal/supplied/privacy-notice.html`, or point
  `LEGAL_PRIVACY_NOTICE_URL` at where McKesson publishes it (see that folder's README). Any HTML
  page or fragment works, tables included. Until the copy is in place, the Privacy Notice links
  open McKesson's page in a new tab: `VITE_LEGAL_EXTERNAL_DOCUMENTS` in the customer app defaults
  to `privacy-notice`. Once the copy is in, set it to `none` and they open `/legal/privacy-notice`.
  TBC: McKesson to supply the copy.

The staff app has no legal links: its pages (the access screens 1.6 to 1.8 and its errors) use the
signed-in message page (Figma 2533:3995), which has no footer.

### 7.6 Abuse protections (Phase 3 review)

- Invitation and reset emails have a per-recipient cooldown, so one inbox cannot be
  flooded. Skipped sends are silent and the answer stays the same.
- Three wrong email codes at activation disable the invitation link (the gateway
  revokes it). Reopening the link does not give more guesses.
- Passkey sign-in allows 3 attempts per sign-in, and each challenge is single use.
  Failures count toward the account lockout.
- A password reset ends the user's existing sessions. A new reset link replaces any
  earlier ones.
- In generic enumeration mode, everyone starts on the password step and is offered a
  passkey, so the screens never show which accounts have one.
- The mock gateway, and the links it shows on screen, only run in local development
  with a localhost web origin.

## 8. Configuration reference

bff-customer (`apps/mckesson-onboard-bff-customer/.env.local`):

| Variable                                   | Default            | Notes                                                              |
| ------------------------------------------ | ------------------ | ------------------------------------------------------------------ |
| `SIGNIN_GATEWAY`                           | `okta`             | `mock` is refused outside local/development                        |
| `WEB_ORIGIN`                               | —                  | Required with `mock`; the CSRF origin                              |
| `MOCK_SIGNIN_PASSWORD`, `MOCK_SIGNIN_CODE` | —                  | Test-only values for the mock gateway                              |
| `MOCK_SIGNIN_LOCKOUT_THRESHOLD`            | 5                  | Mock only                                                          |
| `SIGNIN_ENUMERATION_MODE`                  | `explicit`         | TBC by McKesson Identity & Security                                |
| `SIGNIN_TRANSACTION_TTL_SECONDS`           | 600                | One attempt, email to code                                         |
| `SIGNIN_MAX_CODE_ATTEMPTS`                 | 3                  | Designs: "Attempt 2 of 3"                                          |
| `SIGNIN_RESEND_COOLDOWN_SECONDS`           | 30                 |                                                                    |
| `SIGNIN_REFERENCE_PREFIX`                  | `MCK-AUTH`         | Support reference on 3.14                                          |
| `SIGNIN_AUDIT_HMAC_KEY`                    | random per process | Key for email fingerprints in the audit log; set outside local dev |

Phase 2 additions:

| App          | Variable                                                                | Notes                                                                    |
| ------------ | ----------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| bff-customer | `STAFF_EMAIL_DOMAINS`, `STAFF_SIGNIN_URL`                               | Staff domain discovery; off unless both are set (TBC domains)            |
| bff-internal | `STAFF_PENDING_URL`                                                     | No longer used: a sign-in with no role is a plain refusal with a reference                 |
| bff-internal | `LOGIN_FAILURE_URL`                                                     | 1.10 lives in the customer app: `<customer app>/login/error?who=staff`   |
| both BFFs    | `SESSION_WARNING_SECONDS`                                               | 1.9a lead time (a fifth of idle, max 300)                                         |
| bff-internal | `SIGNIN_GATEWAY=mock`, `CUSTOMER_SIGNIN_URL`                            | LOCAL DEV ONLY mock McKesson sign-in                                     |
| web-internal | `VITE_CUSTOMER_APP_URL`, `VITE_IT_SUPPORT_URL`, `VITE_REQUEST_ROLE_URL` | Links (TBC; contact links default to mckesson.com/contact-us)            |

web-customer (`apps/web-customer/.env.local`): `VITE_AUTH_PROVIDER=bff` turns on
the screens. The `VITE_*_URL` link targets are TBC; unset links render as plain text.
