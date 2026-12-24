# Tenancy, access and security checks (E, F, H)

Reference for `sree_reviews`. A round reads the checks it owns (SKILL.md step 6) from this file before it starts them.

### E. Cross-tenant data access (ADR-0008)
- Every query, repository method, proxy call and cache that returns or changes tenant-owned data: is it limited by
  `tenant_scope` / `TenantScope` (no tenants means nothing)? Does the by-id read or write check the row's tenant against the
  caller's scope and answer a foreign id exactly like a missing one (404, same text, same timing class)?
- Joins and sub-selects that reach another tenant's rows; a list/count/aggregate/export/search that ignores the scope; an
  `IN` or `OR` that widens it; a service-to-service call that forwards no tenant or trusts a tenant from the request body or a
  header; an id taken from the URL and not checked against the body; logs, events, outbox rows, audit records, files and
  cache keys that mix tenants.
- The super tenant (McKesson) means visibility only, not extra permissions. A staff user with several tenants: roles are the
  union, scope is the union. An external user with several customer tenants: each site's data stays separate.
- New code that reads a tenant from the token instead of the database, or that adds an "everything" scope for a caller who
  should not have it. Enumeration: does a different answer for "exists elsewhere" vs "does not exist" leak a tenant's ids?

### F. Role-based access (ADR-0007)
- Every new or changed route declares exactly one of `@public`, `@authenticated`, `@requires`, `@requires_any`,
  `@trusted_service`/`@trusted_service_for`; the permission code is the right one, not a sibling's (check the permission matrix
  in `mckesson_db.permission_matrix` and the migrations that map codes to roles). A route and its sibling/proxy/legacy route
  that do the same thing must have the same requirement.
- Permissions are read from the database on every call, never from a token, a cookie or the request body. A store error is
  a 503, never an allow. A service caller is refused on a user route and the reverse.
- A rule that moves from a role name to a permission (or the reverse): which environments hold that mapping (dev, QA, production),
  and what a role that does not hold it now loses or gains. Name the **consumer** of a permission and check whether the role
  already held an equivalent one before calling it an escalation.
- A diff that removes an `is_active` / soft-delete filter from a permission or role read is a privilege regression, even when it
  arrives through a revert.
- A permission added or mapped by a migration: which roles gain it, does any role that held nothing now get a sign-in, do
  production and dev/QA differ on purpose, is the code also in the matrix module and the Permissions page?
- Visibility rules (`app/visibility.py`): task/case/queue access by role (team lead, specialist, case owner, full-view
  roles) is applied on every read and write path of the change, including events, outbox, uploads and the view template.
- Role-gated UI: the staff app and customer app gate by the permissions the backend returns, not by role names hard-coded.
- Privilege boundaries: an editor approving their own draft, an assigner picking an owner outside their pool, a department
  lead acting on another department, a disabled or revoked user still holding a session, an admin-only action reachable by a
  non-admin proxy.

### H. Security (beyond tenancy and permissions)
- Secrets, tokens, keys or passwords in code, tests, Helm values, scripts, docs or logs; a value that should come from Key
  Vault or the environment written into the repo or a database row.
- PII/PHI (names, emails, phones, addresses, DEA/NPI/licence numbers) or credentials/bodies in a log line, an event, an error
  message, a metric label, a trace attribute or a file name; vendor error text shown to a user.
- Injection and unsafe input: unsafe deserialization (`pickle`, `yaml.load`, `eval`), SQL built from strings, `text()` with interpolated values, shell or path built from input,
  unvalidated URLs fetched by the server (SSRF), unsafe deserialisation, regex that can blow up, file upload type/size/name
  not checked, HTML rendered from data without escaping (`dangerouslySetInnerHTML`), open redirects, CORS or cookie flags loosened.
- Authentication and session handling: a new unauthenticated path, rate limit missing on a sign-in or recovery route, a
  response that tells an attacker whether an account exists, a token or cookie kept longer than intended.
- **Published pages (`docs/public/`, served with no sign-in): sweep them all in the first pass.** For **every** page the PR adds, moves in or
  changes, search with the text around each hit, because a page is often one very long line
  (`git grep -n -i -o -E ".{0,60}(<words>).{0,60}" pr-<n> -- <page>`), for: `known gap|weakness|accepted limit|untested|to be confirmed`,
  `rate limit|lockout|enumeration|nonce|replica|WAF|mTLS`, `CIDR|10\.[0-9]|172\.[0-9]|192\.168`, host names, environment switches and operator SQL.
  A hit is a page to read, not a finding: report text that shows an outsider an open weakness, an exact threshold, an internal address or a way to
  reset access. Report **all** such pages at once and list the pages swept in the ledger.
- A new dependency or image: pinned, from a trusted source, needed.
