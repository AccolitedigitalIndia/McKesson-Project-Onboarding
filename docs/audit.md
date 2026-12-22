# Sign-in audit (Phase 0, read-only)

Author: Mehzabeen Malik
Date: 2026-11-19
Status: draft for review. Nothing in the codebase or in Okta was changed.

## How this audit was done

- Read the code on `main` (`a96f5cd`) and on the two staff sign-in branches, `feature/okta-internal-users` and `feature/okta-login-only` (both by Saiman Qureshi, 2026-11-18 and 19).
- `feature/okta-login-only` carries the same sign-in code as `feature/okta-internal-users` (no difference under `packages/python/mckesson-onboard-auth-core`, `packages/js/auth`, `apps/mckesson-onboard-bff-internal`, `apps/web-internal` or the customer auth files). It is branched from current `main` without the unrelated rules-service work. **This audit treats `feature/okta-login-only` as the baseline** ("what the team built"). It is not merged into `main` yet.
- Ran the baseline's auth tests in a throwaway worktree: auth-core 17 passed, bff-internal 31 passed, bff-customer auth/session/access 47 passed.
- Ran the apps locally on `main` and captured the built screens at desktop and mobile widths.
- Read the Figma wireframes (node 404:12) and the branded design (418:1712).
- **Not done:** I have no access to the Okta admin console and did not call the Okta tenant at all, not even its public metadata. You haven't yet confirmed which tenant I may use. Every statement about Okta configuration below is marked as _needs Okta admin check_.

---

## A. How sign-in is built today

### Stack and layout

| Part                        | What it is                                                                                                                                   |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `apps/web-internal`         | Staff SPA (React 19, Vite, port 5174). Command Center dashboard plus a login page.                                                           |
| `apps/web-customer`         | Customer SPA (React 19, TanStack Router, port 5173). Also still contains `/internal/*` staff pages and a demo "Choose an experience" picker. |
| `apps/mckesson-onboard-bff-internal`         | FastAPI back end for staff (port 8001). On the baseline it owns staff sign-in.                                                               |
| `apps/mckesson-onboard-bff-customer`         | FastAPI back end for customers (port 8000). On the baseline it also runs cookie sign-in.                                                     |
| `packages/python/mckesson-onboard-auth-core` | New on the baseline. Shared server-side Okta login (`session_login/`) and token checks (`oidc.py`).                                          |
| `packages/js/auth`          | Front-end auth providers: `okta.ts` (browser redirect, on `main`) and `bff.ts` (cookie via back end, baseline).                              |

The front end reaches its back end through the Vite dev proxy on the same origin: `/auth/*` and `/api/*` go to the BFF (see `apps/web-internal/vite.config.ts` and `apps/web-customer/vite.config.ts` on the baseline). Deployed, the customer app talks to a container-hosted API (see the CSP in `apps/web-customer/public/staticwebapp.config.json`).

### Which Okta pattern

**Redirect to Okta-hosted sign-in pages. No embedded widget and no custom Identity Engine screens.**

- **On `main`:** a browser redirect with okta-auth-js. See `packages/js/auth/src/okta.ts:82-85` (`signInWithRedirect`). Tokens are kept in browser `sessionStorage` (line 42).
- **On the baseline:** the back end builds a standard authorization URL and redirects. See `packages/python/mckesson-onboard-auth-core/src/auth_core/session_login/oidc_client.py:41-54` (`build_authorize_url`) and `router.py:38-45` (`GET /auth/login`).
  - The URL carries only `client_id`, `response_type=code`, `scope`, `redirect_uri`, `state`, `nonce`, `code_challenge` and `code_challenge_method`.
  - There is no `login_hint`, `acr_values`, `prompt` or `max_age`.
  - The front end only navigates to `/auth/login` (`packages/js/auth/src/bff.ts:75-78`).
- **No IDX code anywhere.** I searched every remote branch for `idx` API use, `interaction_code`, `acr_values`, `login_hint`, `authenticator`, the Sign-In Widget and `/api/v1/authn`. The only matches were an unrelated loop variable in `customers_store.py` and `onboarding.py`.

So the email, password and code screens a user sees today are Okta's own pages. Nothing in our code renders them or decides their order.

### Identity Engine or Classic

**Not provable from code.** By inference, it is likely Identity Engine: the reported behaviour (identifier screen, then code, then password) is Identity Engine's identifier-first flow, while Classic asks for username and password on one page. _Needs Okta admin check_ (Admin console → Settings → Account, or the org's sign-in widget version).

### One org or two, one app or two

- **Code intent:** `auth_core/oidc.py:3-6` says "workforce Okta for bff-internal, customer Okta for bff-customer", which suggests two orgs. `apps/mckesson-onboard-bff-internal/.env.local:3` also says "Okta Web (confidential) app in the workforce org".
- **Local config:** your local `.env` files (from `main`) point both web apps at the **same Okta host and the same `/oauth2/default` authorization server**, with **different client IDs**. I compared the values without printing them.
- **Conclusion:** at least locally there is one org with one custom authorization server and two OIDC apps. Whether production has separate workforce and customer orgs is a **decision for McKesson Identity**, and it changes the design. A single 0.1 screen can't serve two orgs without a discovery step that picks the org first.

### "Does this user exist" and "what account type is this"

- **Existence:** not checked by our code. Okta's hosted identifier screen does it.
- **Account type:** decided **after** sign-in, by group membership.
  - `auth_core/oidc.py:112-121` (`internal_groups()` and `is_internal()`): a user is staff if their token's `groups` claim contains any value in `INTERNAL_GROUPS` (default `onboarding:admin`).
  - `apps/mckesson-onboard-bff-customer/src/app/routes/me.py` returns `isInternal`, plus the customer link from the database (`access.py:61-73`, `resolve_link`).
- **Domain discovery:** **not implemented.** There are no Okta IdP routing rules in code or config, and no email-domain logic.
  - Wireframe 1.1 ("We recognized your McKesson address") assumes it. Today the user picks the app by opening its URL.
  - The customer app's `/` route (`apps/web-customer/src/routes/index.tsx:11-22`) sends linked customers to `/onboarding/welcome`, non-staff without a link to `/no-access`, and staff to the demo experience picker.
  - The staff app has **no** account-type check (see D).

### Session handling

|                   | `main`                                                           | Baseline                                                                                                                                                                                                                         |
| ----------------- | ---------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Where tokens live | **Browser** `sessionStorage` (`packages/js/auth/src/okta.ts:42`) | Server memory (`auth_core/session_login/sessions.py:59-86`). Browser holds only a session cookie.                                                                                                                                |
| Cookie            | n/a                                                              | `HttpOnly`, `SameSite=Lax`, `Secure` from `COOKIE_SECURE` (forced true outside dev, `settings.py:77-80`), `Path=/`, `Max-Age` = absolute timeout (`router.py:123-131`). Names `bff_internal_session` and `bff_customer_session`. |
| Session id        | n/a                                                              | Random 32 bytes, stored only as a SHA-256 hash (`sessions.py:22-23`).                                                                                                                                                            |
| Timeouts          | Okta token lifetime                                              | Idle 1800 s and absolute 28800 s, from env (`settings.py:89-90`). Checked on each request (`deps.py:94-100`).                                                                                                                    |
| Refresh           | okta-auth-js autoRenew                                           | Server-side refresh-token rotation (`deps.py:102-128`).                                                                                                                                                                          |
| Logout            | `signOut` with post-logout redirect (ends the Okta session)      | `POST /auth/logout`: same-origin check, deletes the session, revokes refresh and access tokens (`router.py:134-156`). **Does not end the Okta session** (no `/v1/logout` with `id_token_hint`).                                  |
| Multi-instance    | n/a                                                              | In-memory store, so sessions are lost on restart and not shared across replicas (noted in `sessions.py:3-6`).                                                                                                                    |

### Access, groups and roles after sign-in

- **Groups:** read from the ID token's top-level `groups` claim (`oidc.py:95-109`). That needs a groups claim configured on the authorization server (_needs Okta admin check_).
- **Roles:**
  - **Staff:** none. The callback only logs groups: "Role/function mapping is owned elsewhere and deferred" (`router.py:95-103`). A separate `permission_metrix_task` branch adds a permission-matrix sync API to bff-internal; I didn't review it in depth.
  - **Customers:** `CustomerLink.role` comes from the database link (`me.py:31`).
- **Customer data scope:**
  - `require_customer_access` and `require_internal` (`access.py:76-88`) enforce scope **only when `DATABASE_URL` is set and `DEMO_MODE` is off** (`access.py:28-29`). Otherwise access is unscoped by design (fixture mode).
  - Staff are not scoped at all.
- **Staff app:** no access or role check in either `apps/mckesson-onboard-bff-internal` or `apps/web-internal`. Any user who completes Okta sign-in for that app reaches the Command Center.

---

## B. Root cause of the wrong order (code before password)

| Check                                                                   | Evidence                                                                                                                                                                | Finding                                                                                                                                                                            |
| ----------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| App code picks the authenticator                                        | `build_authorize_url` sends only standard OIDC parameters (`oidc_client.py:41-54`). No IDX calls on any branch. On `main`, okta-auth-js uses `signInWithRedirect` only. | **App code does not choose the authenticator or the order.** Ruled out.                                                                                                            |
| App asks for a particular assurance (`acr_values`, `prompt`, `max_age`) | None sent.                                                                                                                                                              | Ruled out. Nothing pushes Okta toward a particular factor.                                                                                                                         |
| Authentication policy rule on the app                                   | No access.                                                                                                                                                              | _Needs Okta admin check._ Likely cause: a rule that allows "any 1 factor type", or "any 2 factor types" without requiring Password, so a possession factor (Email) can come first. |
| Email authenticator enrolled "for authentication and recovery"          | No access.                                                                                                                                                              | _Needs Okta admin check._ If Email is allowed for authentication, Okta can offer it first and even accept it as the only factor.                                                   |
| Authenticator order and "password required" in the policy               | No access.                                                                                                                                                              | _Needs Okta admin check._                                                                                                                                                          |
| Identifier-first vs password-first, org vs app level                    | No access. In Identity Engine, the hosted widget's first screen depends on the global session policy and the app's authentication policy.                               | _Needs Okta admin check._                                                                                                                                                          |

**Which layer owns the fix:**

- **Today: Okta policy only.** Our code can't influence the order, because Okta renders and sequences those screens.
- **After the custom screens:** if we build the email, password and code screens ourselves (required to match 0.1, 3.1 and 3.4), the app code also has to pick Password first and Email second. The policy must still enforce it, so a direct or crafted request can't reverse it. **Final answer: both.** The policy is the control and the app follows it.

Proposed policy change (the Phase 1 change request will have exact values):

- Global session policy: Password required as the first factor for these apps' users. Okta-hosted passwordless sign-in off.
- App authentication policy: one rule, "Password + Email", with possession factors limited to Email. Remove any "any 1 factor" rule.
- Email authenticator: used for MFA and recovery, **not** as a standalone authentication method.
- Re-authentication: every sign-in, or whatever interval Identity sets. Otherwise the Okta session can skip password and MFA (see D7).

---

## C. Screen gap report

**What is built:**

- Customer `/login`: header with logo, then an Okta-mode "Sign In with Okta" button, or a mock-mode email field with a "Sign in" button.
- Staff `/login`: unstyled, "McKesson Internal Web Site" with a "Sign In with Okta SSO" button.
- Staff `/auth/callback` error: unstyled text.
- Customer `/no-access`: "No customer account linked".
- Customer `/`: demo experience picker.

The password and code screens are Okta-hosted and outside our code. I didn't capture them, since that needs the tenant.

Severity: **High** means it blocks the confirmed model or causes a security or compliance gap. **Medium** means a wrong flow or a missing state. **Low** means cosmetic.

| Screen                          | Expected (wireframe, adjusted to the model)                                                                                                                                                                                                                      | Actual                                                                                                                                                                                                                                                          | Severity                                                                                               |
| ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| 0.1 Email                       | Our page. Two-column layout (branded design 418:1712: photo left, white card right). "Sign in to McKesson OnBoard", "Email address" field, Continue, "Forgot which email you used?", access help text, Terms and Privacy line, Do Not Sell notice, footer links. | Customer: logo bar, "Sign in", one button that leaves for Okta (Okta mode). Staff: unstyled page with "McKesson Internal Web Site" and an SSO button. No card, image, help links, legal line, Do Not Sell notice or footer. Two separate entry points, not one. | High                                                                                                   |
| 0.2 Account not recognised      | Our page with an inline error and "Contact your McKesson representative". Copy "email" only (wireframe still says "ID or email").                                                                                                                                | Not built. Okta decides what an unknown user sees.                                                                                                                                                                                                              | High (also see the enumeration item in D)                                                              |
| 0.3 Forgot which email          | Company name or phone, then Send reminder.                                                                                                                                                                                                                       | Not built.                                                                                                                                                                                                                                                      | Medium. **Needs a decision**: the branded design replaces this with "Contact McKesson Representative". |
| 0.4 Reminder sent               | "Check your email" with a neutral "If we found a match" message, Resend, Back.                                                                                                                                                                                   | Not built.                                                                                                                                                                                                                                                      | Medium (same decision as 0.3)                                                                          |
| 0.5 Post-sign-in routing        | "Taking you to your workspace…" while access is checked.                                                                                                                                                                                                         | Customer `/` route resolves `/me` with no visible state. Staff: none.                                                                                                                                                                                           | Medium                                                                                                 |
| 1.4 Role resolution             | "Setting up your workspace…"                                                                                                                                                                                                                                     | Not built. No roles exist yet.                                                                                                                                                                                                                                  | Medium                                                                                                 |
| 1.5 Command Center landing      | Header (OnBoard, Support, Admin settings, Sign out), Command Center, footer.                                                                                                                                                                                     | Built in `web-internal` (dashboard with top nav). Not compared in detail with Figma, since it's outside the sign-in scope.                                                                                                                                      | Low                                                                                                    |
| 1.6 No application access       | "You don't have access to McKesson OnBoard", Contact IT Support (ServiceNow category TBC), Sign out.                                                                                                                                                             | Customer `/no-access` has different copy ("No customer account linked"), no support route and no footer. Staff: none. Any signed-in user gets in.                                                                                                               | High                                                                                                   |
| 1.7 Role pending                | "Your role is being set up", Request a role, Contact IT Support, Sign out.                                                                                                                                                                                       | Built: `web-internal` `/role-pending`, for a signed-in person whose access reads `role_pending`. A sign-in with no role no longer lands here: it is refused with a reference (failure screen 1.10).                                                             | Medium                                                                                                 |
| 1.8 Access denied               | "You don't have access to this page", Return to my dashboard, Contact IT Support.                                                                                                                                                                                | Not built. No page-level role checks.                                                                                                                                                                                                                           | Medium                                                                                                 |
| 1.9a Session expiry warning     | Modal with countdown, "Stay signed in" and "Sign out now".                                                                                                                                                                                                       | Not built. Idle timeout exists on the server (1800 s) but the UI isn't told.                                                                                                                                                                                    | Medium                                                                                                 |
| 1.9b Signed out                 | "You've been signed out", Sign in again.                                                                                                                                                                                                                         | Not built. Sign-out goes straight to `/login`.                                                                                                                                                                                                                  | Medium                                                                                                 |
| 1.10 Sign-in failure (staff)    | "We couldn't sign you in", Try again, Contact IT Support, reference code.                                                                                                                                                                                        | Unstyled "Sign-in failed" with the raw error and a link. A failed callback on the back end returns raw JSON (400/401 `HTTPException`) and no reference code.                                                                                                    | High (no reference code, raw errors)                                                                   |
| 3.1 Password                    | Our page. "Welcome back", masked email, Password with Show, Forgot password?, "Not you? Use a different email", "Use a passkey instead".                                                                                                                         | Okta-hosted.                                                                                                                                                                                                                                                    | High                                                                                                   |
| 3.2 Wrong password              | Inline error, keeps the masked email.                                                                                                                                                                                                                            | Okta-hosted.                                                                                                                                                                                                                                                    | High                                                                                                   |
| 3.4 Emailed code                | Our page. "Verify it's you", masked email, 6-digit input, Resend, Verify, invalid-code error.                                                                                                                                                                    | Okta-hosted, and shown **before** the password (defect 1).                                                                                                                                                                                                      | High                                                                                                   |
| 3.5 Account locked              | "Your account is temporarily locked", Reset your password, Contact support.                                                                                                                                                                                      | Okta-hosted.                                                                                                                                                                                                                                                    | Medium                                                                                                 |
| 3.14 Sign-in failure (customer) | As 1.10, with "Contact support" and a reference code.                                                                                                                                                                                                            | As 1.10.                                                                                                                                                                                                                                                        | High                                                                                                   |
| 3.16 Account not activated      | "Your account isn't activated yet", Resend my invitation, Contact support.                                                                                                                                                                                       | Not built.                                                                                                                                                                                                                                                      | Medium                                                                                                 |

**Applies to every screen:**

- **Footer links and Do Not Sell notice:** missing on every built screen. That's a High compliance item.
- **Responsiveness:** at 375 px the customer header keeps a fixed 135 px horizontal padding (`login.tsx` `LoginShell`, `px-[135px]`), so the logo is squeezed. There's no layout change for narrow screens. Low today, but every new screen must handle mobile.
- **Error and empty states:** mostly missing. Loading states are plain text ("Redirecting...", "Signing you in...").
- **McKesson logo:** present on the customer login only.

### Conflicts between the branded design (418:1712), the wireframes and the model

These need your call:

1. **Footer links.**
   - Requirement: Help, Contact, Privacy Notice, Terms of Use and Do Not Sell My Information.
   - Branded design: Privacy Notice, Terms of Use and Contact Us only. No Help, no Do Not Sell link and no Do Not Sell notice.
   - Wireframe 0.1: has all of them plus the notice.
   - **Proposal:** use the requirement and the wireframe, styled like the branded design.
2. **Help copy on 0.1.** The design has "Forgot your email? If you are a McKesson customer, Contact McKesson Representative" and "For other inquiries, Contact IT Support". The wireframe has "Forgot which email you used?" (leading to the 0.3 and 0.4 self-service lookup) and "Don't have access yet?". Do we build the 0.3 and 0.4 lookup or not? The lookup is also an enumeration risk (see D).
3. **Legal line.** The design has "By signing in, you understand and agree to the Terms of Use and Privacy Notice". The wireframe has "By continuing, you agree to the Terms of Use and acknowledge the Privacy Notice". The wording needs Legal sign-off.
4. **Product name.** The design says "McKesson Onboard". The wireframes and your brief say "OnBoard".
5. **Left panel copy.** The wireframes use a staff message ("Welcome to McKesson OnBoard.") and a customer message ("Get your practice up and running, faster"). With one shared 0.1 screen we don't know the user's type yet. The branded design shows only a photo. **Proposal:** a photo with no type-specific copy on 0.1. Use type-specific copy only after the email step, if at all.
6. **"Use a passkey instead" on 3.1.** Passkeys are for customers. Should staff see this option?
7. **1.1 "Taking you to McKesson sign-in…".** Superseded along with 1.2 and 1.3? I assume it is, since staff use the same screens.
8. **Support wording.** "Help Centre" uses British spelling, and "Contact IT Support" (staff) differs from "Contact support" (customer). Who owns support for each audience, and what are the ServiceNow categories (TBC)?
9. **Post-sign-in screens.** 0.5 and 1.4 to 1.9 use a different header ("OnBoard", Help) with no branded design. Should I style them with the 418:1712 tokens?

---

## D. Security problems noticed (not fixed)

| #   | Issue                                                                         | Where                                                                                                                      | Notes                                                                                                                                                                                                                                                |
| --- | ----------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| D1  | **Okta tokens in the browser** on `main`                                      | `packages/js/auth/src/okta.ts:42` (`sessionStorage`), both web apps                                                        | Fixed on the baseline (server-side session). Stays a live issue until the baseline merges.                                                                                                                                                           |
| D2  | **Any authenticated user reaches the Command Center**                         | `apps/mckesson-onboard-bff-internal/src/app/main.py`, `apps/web-internal/src/router.tsx:16-23`                                              | No group or role check. Only Okta app assignment protects it (_needs Okta admin check_).                                                                                                                                                             |
| D3  | **Customer scope is off unless `DATABASE_URL` is set and `DEMO_MODE` is off** | `apps/mckesson-onboard-bff-customer/src/app/access.py:28-29, 78`                                                                            | Not deny-by-default. Staff are never scoped.                                                                                                                                                                                                         |
| D4  | **Default experience when the type is unknown**                               | `apps/web-customer/src/routes/index.tsx:16-17`                                                                             | If `/me` returns 503 in dev, the user gets the experience picker, not 1.6. Allowed only in dev, but the model says never.                                                                                                                            |
| D5  | **No rate limits on sign-in routes**                                          | `auth_core/session_login/router.py` (`/auth/login`, `/auth/callback`, `/auth/logout`). bff-internal has no limiter at all. | bff-customer's limiter covers only `mock-token` and some data routes.                                                                                                                                                                                |
| D6  | **Unbounded pending-login store**                                             | `sessions.py:75-79`                                                                                                        | Each `GET /auth/login` adds an entry, pruned only after 600 s. With no rate limit, repeated calls can fill memory.                                                                                                                                   |
| D7  | **Logout leaves the Okta session alive**                                      | `router.py:134-156`                                                                                                        | Tokens are revoked, but the next "Sign in" can pass silently on the Okta session, skipping password and MFA, depending on policy. That conflicts with "no one reaches either experience without all three steps".                                    |
| D8  | **User enumeration**                                                          | Okta-hosted identifier screen today, and designs 0.2, 0.3, 0.4 and 3.16                                                    | Whether Okta reveals "no account" depends on its settings (_needs Okta admin check_). The designs reveal it by intent. Your proposed config switch with a "generic" mode applies. Note that 3.16 ("not activated") also confirms the account exists. |
| D9  | **Raw error text shown to users**                                             | Staff `CallbackPage` shows `err.message`. The back-end callback returns `detail` JSON.                                     | No reference code, and Okta's `error_description` text can reach the UI on `main` (`okta.ts:97-99`).                                                                                                                                                 |
| D10 | **Audit log is incomplete**                                                   | `router.py:97-103` logs `sub`, email and groups on success                                                                 | No IP, no correlation ID in the auth log line, no failure or lockout events, no logout event. It also logs email, which is personal data, so a retention decision is needed.                                                                         |
| D11 | **No CSP or security headers on staff app hosting, or on the BFFs**           | Only `apps/web-customer/public/staticwebapp.config.json` sets CSP, HSTS and X-Frame-Options                                | That CSP also hard-codes one Azure API hostname, so it should move to config.                                                                                                                                                                        |
| D12 | **Cookie hardening**                                                          | `router.py:123-131`                                                                                                        | No `__Host-` prefix. `SameSite=Lax` is adequate with the Origin check on POST, but `Strict` should be considered.                                                                                                                                    |
| D13 | **Sign-in starts on GET**                                                     | `router.py:38`                                                                                                             | Login CSRF is low risk, but a forced redirect is possible. Using POST with an origin check, or a state bound to a pre-login cookie, is safer.                                                                                                        |
| D14 | **Mock auth decodes JWTs without verifying them**                             | `apps/mckesson-onboard-bff-customer/src/app/auth.py:91-93`                                                                                  | Gated on `ENVIRONMENT` in (local, development, dev) **and** `MOCK_AUTH=true`, and fails closed otherwise. Acceptable for dev, but a deploy with `ENVIRONMENT=dev` would open it.                                                                     |
| D15 | **Sessions don't survive restarts or scale out**                              | `sessions.py`                                                                                                              | Users are signed out on every deploy, and two replicas don't share sessions. That's an availability issue, but sticky-session workarounds tend to weaken security.                                                                                   |

**Checked and fine on the baseline:** PKCE (S256), state (single-use, 10-minute expiry), nonce verified on the ID token, signature, issuer, audience and expiry validated against the JWKS with algorithms limited to RS256 and ES256, the `cid` pin for access tokens, the client secret marked `repr=False`, token bodies never logged (`oidc_client.py:81-82`), the session id stored hashed, the Origin check on logout, a refusal to boot outside dev when misconfigured, and DPoP already behind a flag (`OKTA_DPOP_ENABLED`).

---

## Repo hygiene against your Git-host rules (for awareness)

- **Bitbucket references** are in `README.md` (workspace name, `bitbucket.org` SSH steps, clone URL), `scripts/bb` (calls `api.bitbucket.org`) and `bitbucket-pipelines.yml`. The baseline branch also edits `bitbucket-pipelines.yml` (+6/−1). I won't touch any of these unless you ask. If my changes need README edits, I'll use placeholders.
- **`.env` files:** `.gitignore` ignores real `.env` files, and only the shared `.env.local` / `.env.dev` defaults are tracked. A pattern scan of all history found no Okta API tokens, client secrets, Anthropic keys, Azure account keys or private keys. That's a pattern scan, not a full secrets audit.
- **No PRs from me:** your brief says not to use Bitbucket pull requests, so I won't open one. That replaces what we set up earlier.

---

## Decisions I need before Phase 1

1. **Baseline.** Build on `feature/okta-login-only`? It isn't merged. My branch `MPL-838-Authentication-and-Identity-Access-FE` is off `main`, so I'd bring that work in by merging or rebasing, or wait until the team merges it. Coordinate with Saiman.
2. **Custom screens vs Okta-hosted.**
   - To match 0.1, 3.1 and 3.4 and to control the order in the UI, the sign-in screens must be ours and call Okta Identity Engine (the interaction code flow) through the back end. That replaces today's redirect step, though it keeps the session, cookie and token-check layer. It also needs the "Interaction Code" grant enabled on the apps and the authorization server, which is an Okta admin change.
   - Okta's supported way to drive IDX is through its SDKs. To my knowledge there's no Python IDX SDK, so the options are:
     - (a) call the IDX endpoints directly from the Python BFF (Okta discourages using them outside its SDKs);
     - (b) a small Node service using okta-auth-js IDX on the server;
     - (c) stay Okta-hosted and only brand the hosted page (an Okta custom domain plus a customised widget). Option (c) can't fully match the designs, and Phase 3 explicitly asks for custom screens.
   - I need your choice, and Identity's agreement.
3. **One org or two.** Production: one Okta org for staff and customers, or separate workforce and customer orgs? With two orgs, the 0.1 email step has to pick the org before anything else.
4. **Domain discovery.** Are McKesson staff federated to a corporate IdP (for example Entra ID) through Okta routing rules? If so, staff wouldn't see our password and code screens, which contradicts the model. If not, "domain discovery" here means our own email-domain or attribute check after the email step. Which is it?
5. **Account type source.** The groups claim (`INTERNAL_GROUPS`), a profile attribute (for example `userType`), or both? Who maintains it in Okta?
6. **Where the shared 0.1 screen lives.** Staff and customer apps are on different origins, with separate BFFs, cookies and Okta apps. One entry point means either one sign-in host that routes into both apps (shared session, or a handoff), or one app hosting both experiences.
7. **Enumeration default.** Ship with designed mode (0.2) or generic mode? I'll build both behind config either way. McKesson Identity and Security should own the default.
8. **The design conflicts above** (C, items 1 to 9).
9. **Okta dev tenant.** Which tenant I may use for read-only checks and the manual test script, and whether I may read its public metadata (`/.well-known/openid-configuration`).
