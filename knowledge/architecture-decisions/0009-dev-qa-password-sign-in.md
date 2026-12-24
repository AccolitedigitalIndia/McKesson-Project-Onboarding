# ADR-0009: Email + password sign-in for the dev and QA environments

- **Status:** Proposed (built on branch `feat/dev-qa-password-login`, cut from `wf-engine/impl`).
- **Date:** 2026-12-13
- **Scope:** a second way to sign in, only in `dev` and `qa`. **Out of scope:** production and any
  other environment; MFA, self-registration, password reset by email; replacing Okta.

## 1. Context

Okta is the identity provider (ADR-0001, ADR-0004, ADR-0006). The dev and QA environments use
Okta *developer* tenants, which limit who can be provisioned, so people cannot sign in to those
environments without an Okta account. CLAUDE.md said there is no mock sign-in and no demo mode; that
stays true for production and for the Okta flow. This ADR adds one explicit, environment-limited
exception.

## 2. Decision

1. **D1: separate routes.** In both BFFs (`bff-customer` serves only `external` users,
   `bff-internal` only `internal` users): `POST /auth/password/login` `{email, password}` answers `204`
   and sets the same session cookie an Okta sign-in sets; `POST /auth/password/status` `{email}` says
   whether the address has chosen a password (and gives its two security questions if not);
   `POST /auth/password/set-password` lets a user with no password choose one (D3). All three are
   public and same-origin only. The Okta routes are not changed.
2. **D2: one session path.** After the password is checked, the route calls the same
   `SessionService.login` as the Okta sign-in (active status, tenant, permissions, one session per
   user). Authorization (ADR-0007) and tenancy (ADR-0008) are untouched: permissions are still read
   from the database on every call, and service tokens are minted from the live session as before.
   The session row has `idp_issuer = 'password-login'`, no `idp_session_id` and no refresh token.
   `user_addon_info.okta_user_id` stays NULL (it is optional).
3. **D3: people are created by us; users choose their own password once.** For each person we collect
   the email and two security questions with answers (free text). They are added to
   `USERS` in the migration `PWLOGIN_0002` (the same list in dev and qa), which creates the user,
   tenant membership, role and a `user_credential` row **without a password**. The file holds only
   argon2id hashes of the answers, made with `python -m session_login.provision_hash`; the
   two questions are stored as typed. On `/login/ba` the user enters the email; if no password is set
   the page asks for both answers and, if both match, for a new password
   (12 characters or more, twice). It works once (guarded by `password_hash IS NULL`), has its own
   lockout (5 failures, 15 minutes), checks both answers every time and refuses with one answer.
   (The date of birth was asked as a third secret until `PWLOGIN_0003`; it was dropped because it
   added typing and little protection, so the proof is now two answers. `dob_hash` stays in the table,
   unused and nullable, for rows made before.)
   `PWLOGIN_0002` also maps `portal.admin` to its permissions (a frozen copy of the matrix) in dev and
   qa only, because `ROLE_0001` left every role empty and a staff user whose role holds nothing gets no
   session. `PWLOGIN_SEED=off` skips the people and the grant; the test suites use it.
   There is no self-registration and no emailed reset; a forgotten password is reset by an operator
   clearing `password_hash` in the database (`UPDATE onboard.user_credential SET password_hash = NULL WHERE user_uid = ...`), after which the person goes through the set-up questions again (not for the accounts the last addendum names).
4. **D4: storage.** `onboard.user_credential` (argon2id hashes of the password and the
   answers; the two questions; `failed_attempts`/`locked_until` for the sign-in and
   `setup_failed_attempts`/`setup_locked_until` for the first-time set-up), one row per user, deleted
   with the user; `password_hash` is NULL until chosen. Five failed attempts lock the account for 15 minutes;
   the counters are in the database, so they hold across replicas. Passwords are at least 12
   characters (checked when set, not when signing in).
5. **D5: only dev and qa, six ways.**
   - The BFF refuses to start if `PASSWORD_LOGIN` is on and `ENVIRONMENT` is not `dev` or `qa`
     (an unset `ENVIRONMENT` counts as production). The route is not mounted otherwise (404).
   - The Helm chart refuses to render the flag when `global.environment` is not `dev` or `qa`.
   - The Alembic revisions `PWLOGIN_0001` (table) and `PWLOGIN_0002` (users) act **only** when `ENVIRONMENT` is `dev` or
     `qa`; elsewhere (unset included) `upgrade()` and `downgrade()` do nothing and log
     `migration_skipped_environment_or_host`. Production records the revision as applied and has no table.
     Both migrate Jobs therefore pass `ENVIRONMENT` (`jobs/db-migrate.yaml` through `run-job.sh`,
     and the chart's hook Job from `global.environment`). `alembic check` without it reports the
     missing table, which is expected outside dev and qa.
   - `PWLOGIN_0002` creates no one elsewhere; it records itself as applied and does nothing.
   - A startup warning, `password_login_enabled`, makes it visible in the logs.
6. **D6: every refusal looks the same.** Unknown email, wrong password, wrong user type, no
   credential, locked, disabled, no tenant: one `401` with a support reference; the reason is only in
   the log. Unknown accounts cost the same hash verification. There is no exception: staff with no
   role yet get the same `401` and reference as any other refusal, as the Okta flow now refuses them
   at the failure screen (a plain refusal with a reference, no "role being set up" page).
7. **D7: the page.** The web apps get one new page, `/login/ba`, that nobody links to: people type
   the address. It posts to the route above. The only existing screen that changed is the staff admin
   page (D8), which gains the import section.
8. **D8: administrators import people from a CSV (dev and qa).** The admin page `/internal/admin` of
   the staff app has an "Import users" section with a template kept in the code base
   (`apps/web-internal/public/templates/user-import-template.csv`). It posts the file to
   `POST /api/admin/password-users/import` (`bff-internal`, `roles.manage` only, mounted only where the
   sign-in flag is on, so dev and qa). Columns: `email, display_name, user_type, tenant_code,
   tenant_name, role, is_primary, question_1, answer_1, question_2, answer_2` (a `date_of_birth`
   column from the older template is accepted and ignored). The whole file is checked first (roles, tenants, duplicates,
   at most 100 rows, 256 KB) and **nothing is written if any row is wrong**; the 422 answer lists
   line and column, never a value. Each new person gets a user, a tenant
   membership, a role or `is_primary`, and a credential with no password (the date and answers
   hashed, made before the transaction opens and under the credential-check limit), so they choose
   a password on `/login/ba`. The first administrator, who is needed to use the page at all, is
   created by an operator with `python -m session_login.import_cli users.csv` (it needs
   `ENVIRONMENT=dev|qa` and a route to the database, for example `kubectl port-forward`). **Tenancy
   is not narrowed by the caller**: an administrator holding `roles.manage` may create people in
   any internal tenant (the McKesson super tenant included) and may create customer tenants, as
   `roles.manage` may add a user to a tenant elsewhere (ADR-0008); dev and QA accept this. In QA
   there is no staff web release yet, so there only the operator command works. Someone who already exists is left untouched. Logs carry
   counts and the administrator's id only. The file holds dates of birth and answers in clear text
   on the administrator's machine: handle it like a password list.

## 3. Consequences

- **Accepted risks (dev and QA only).** The password door works for every staff user who has a
  credential, a `portal.admin` holding `roles.manage` included; until a person chooses a password,
  the two answers are the only protection of that account, and they are only as
  secret as the person keeps them. The staff admin page
  shows the "Import users" section in every build, production included (one build serves every environment);
  where the feature is off the server answers 404, so the section is a dead control there, not a door. No production
  or real customer data may be loaded into dev or QA. The request limit trusts exactly one proxy
  (`TRUSTED_PROXY_COUNT`, default 1): check that no Front Door, Application Gateway or other proxy
  sits in front, or raise the count. There is no alerting on lockouts or failed sign-ins (ADR-0005
  defers it). `/login/ba` ships in every web build, production included, with no front-end gate;
  there the route does not exist (404) and the page says it is unavailable.
- **Failure counters lapse.** A failed attempt older than the lock time (15 minutes) no longer
  counts, so four wrong tries a month ago do not make the next one lock the account.
- **A fresh database needs an administrator before `WFR_0001`** (the workflow release approves its
  version with an existing `portal.admin`; see the migration), whether or not this feature exists.

- A real second door exists on the public dev and QA hostnames, limited to accounts that were given
  a password, with a slow hash and a lockout.
- QA no longer exercises only the Okta path unless people choose it; keep an Okta check in at least
  one environment.
- The migrate Job must receive `ENVIRONMENT`; without it the revision silently skips (the safe
  direction) **and is recorded as applied**, so a later run with `ENVIRONMENT=dev` does nothing.
  Recovery: `alembic downgrade RULE_0001` (the revision before `PWLOGIN_0001`; the downgrade is
  safe when the table is missing), then `alembic upgrade head`, both with `ENVIRONMENT=dev` (or `qa`).
- Anyone who knows an address can lock that account for 15 minutes by failing five times; that is
  inherent to a lockout. Each route also has a per-client request limit (`session_login.rate_limit`,
  per minute: 30 for `/status`, 10 for `/login`, 10 for `/set-password`; the client is the
  `X-Forwarded-For` entry the trusted proxy appended, `TRUSTED_PROXY_COUNT`, in the process only, so
  each replica counts for itself), answered with `429` and `Retry-After`. Credential checks are
  bounded at 4 per process; one that finds no free slot within 5 seconds is answered `503` instead
  of queueing, and a contended account row is refused at once. The limit slows probing and lockout
  abuse from one address; it does not stop a determined attacker with many addresses, so the
  sign-in stays limited to dev and QA.
- The first-time proof (two answers) is only as secret as the person keeps it;
  whoever knows them can choose the password first. `/auth/password/status` says whether an address is a
  user here (the page shows its button only for one) and, if it has no password, its two questions, so
  the list of people can be probed one address at a time, at the per-client rate above. Accepted for test
  accounts in dev and qa.
- Logs carry ids and reason codes, never the email, the password or the hash (ADR-0005).

## Amendment: a developer's own machine (`ENVIRONMENT=local`)

The sign-in, its migrations (`PWLOGIN_0001` to `0004`) and the console role (`WFRUNNER_0001`) are also allowed with `ENVIRONMENT=local`, so a developer
can test the staff app and the Workflow Test Console on a local database with the same people and the same `/login/ba` page as dev and QA.
`ALLOWED_ENVIRONMENTS` is `("local", "dev", "qa")` in the app (`session_login.password_login`) and in each of those revisions. Everything else is
unchanged: production, stage and an unset `ENVIRONMENT` still refuse the flag at boot and the migrations still do nothing there. `local` was already
the environment that trusts developer-only switches (the in-process login, the runner), so no deployed environment is affected; a deployment with
`ENVIRONMENT=local` would be a misconfiguration that already opens those other doors.

- **The `local` seed runs only against a local database host.** A developer's `DATABASE_URL` can point at any
  database, and the revisions create people with shared test passwords and give `portal.admin` and
  `system.wf_runner` their permissions. So in `local` each of the five revisions also checks the host of its
  own connection (`runs_here(host=...)`, read from the Alembic bind, never logged): it must be `localhost`,
  `127.0.0.1`, `::1` or `postgres.mckesson.svc.cluster.local` (the Postgres Service of the local kind cluster, `infra/k8s/local`).
  Any other host, or none (a Unix socket), makes the revision do nothing and say so in the log. `dev` and `qa` are
  unchanged (they act whatever the host), and so are production, stage and an unset `ENVIRONMENT` (nothing happens).
- **An existing local database.** A local database that already ran these revisions before `local` was allowed
  recorded them as applied no-ops, so it has no `onboard.user_credential` and none of the people. Downgrade to the
  revision before `PWLOGIN_0001` (`RULE_0001`) and upgrade again, or recreate the database (the `reset-local-db`
  skill does it). The same applies if a revision was skipped because the host was not local.
- **The committed hashes are for throwaway local databases only.** The argon2id hashes of the shared test password
  (`PWLOGIN_0004`) and of the first administrator's answers (`PWLOGIN_0002`) are in the repository, so anyone can
  recover the passwords. They are valid on a database you can drop, never on a shared one; the host check above is
  what keeps `local` from writing them into one by mistake. The chart (`_helpers.tpl`) and the CI job
  "password login refused in prod" refuse `PASSWORD_LOGIN` for every `global.environment` except dev and qa, `local` and `stage` included.

## Addendum: seeded test credentials are retired in dev and QA

Revision `241226_3_CLEANUP_01` removes, in `dev` and `qa` only, the credentials that `PWLOGIN_0002`,
`PWLOGIN_0004` and `ASSIGN_0001` seeded and that nobody has changed, and ends the password sign-in sessions
of the accounts whose seeded password it removed. A password someone chose stays. The users, their roles and
permissions stay too (a workflow release still finds its approver). `local` keeps the seeded credentials, as
the amendment above describes. The downgrade restores nothing. No new revision may seed a committed
password or set-up answer into a shared database.

**Getting a tester a new credential.** Credentials come from the CSV import (D8), with answers that are never
committed:

- The import leaves an existing account untouched (`exists`), so it cannot give a retired account a new
  credential. List each tester under a **new email address**.
- An administrator who can still sign in uses "Import users" on `/internal/admin`
  (`POST /api/admin/password-users/import`); each person then chooses a password on `/login/ba`.
- If no administrator can sign in, an operator imports one first: a new address, `user_type` `internal`,
  `tenant_code` `MCKESSON`, `role` `portal.admin`, with
  `ENVIRONMENT=dev|qa DATABASE_URL=... python -m session_login.import_cli users.csv`
  (from `packages/python/mckesson-onboard-session-login`).
- Delete the CSV file afterwards.

**Accounts whose set-up answers were cleared.** A seeded account that had already chosen a password keeps it, but
has no questions or answers left. The D3 reset does not work on it: clearing `password_hash` alone is refused by
the table's constraint, and the import reports the account as `exists`. If its password is forgotten, import the
person under a new address.

**Retired accounts keep their roles.** They stay active, so case and task assignment can still pick them although
nobody can sign in to them. After the replacements are imported, an administrator removes their roles or disables
them and reassigns their open work, keeping at least one active `portal.admin` (a workflow release needs it as
approver).

## 4. Removal

When the Okta limits are lifted: delete `session_login/password_login*.py` and `passwords.py`, the
`login_with_password` method, the route wiring in both BFFs, the two pages, the chart
guard and values, and add a migration that drops `onboard.user_credential`.

## Workflow releases and the first administrator

A workflow release (`WFR_*`, `packages/python/mckesson-onboard-db/migrations/releases`) is approved by an existing `portal.admin`. With none, it is skipped and recorded (the deploy stays green; the log has `workflow_release_skipped ... reason=no_approver retry_from=<revision>` and `run-job.sh` writes a warning and a step summary). `PWLOGIN_0002` creates the first administrator in dev and QA, so one upgrade normally publishes the release. If none exists, create one with `import_cli`, then run `infra/devops/jobs/workflow-release-retry.yaml` with `RETRY_FROM=<retry_from>`. The chart hook sets `APPLY_WORKFLOW_RELEASES` from `migration.applyWorkflowReleases` (true, but false in `values-prod.yaml` until production's approver is agreed).

A database that ran the earlier order of these revisions (commit `73caab7`, `WFR_0001` before the password-login revisions) needs `alembic stamp RULE_0001` once, then the normal upgrade; the dev database was read at `RULE_0001` (a read-only check, before any deploy from that branch); QA was not checked, so confirm its `alembic_version` first.
