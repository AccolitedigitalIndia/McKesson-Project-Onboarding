# Test automation conventions

Playwright with TypeScript, Chromium only, Node. This page says where things go and how a test is
written, so a new test looks like the ones around it. No BDD or Gherkin: tests are plain Playwright.

## Folders

| Where | What |
| --- | --- |
| `tests/ui/` | Browser tests, one file per feature or screen group |
| `tests/api/` | Tests that call a service directly (no browser) |
| `support/` | Helpers shared by tests; nothing in here is a test |
| `support/pages/` | Page objects: one class per screen group (`LoginPage`, `ActivationPage`, `RecoveryPage`; staff app: `WfConsolePage`, `StaffQueuePage`) |
| `support/auth/` | Every way the suite signs in: customer (mock and real Okta), staff (mock, and the temporary password bypass), and the session helpers |
| `support/config.ts` | The one place that reads environment variables |
| `support/test-data.ts` | Test data (`test-data/*.json`) and the target's profile (`environments.json`) |
| `support/mailbox.ts` | Test addresses (`+e2e-` aliases of `E2E_MAIL_BASE`) and reading their emails (Outlook, `support/ms-graph.ts`) |
| `support/known-defect.ts` | The expected-failure wrapper for open defects |
| `support/summary-reporter.ts` | The summary written after every run (`test-output/summary.md`) |
| `.env` (git-ignored) | Your local settings; `.env.example` lists them all |

## Settings

- Read settings only through `config` (`support/config.ts`). Do not write `process.env` in a spec or
  helper. A new setting is added to `config.ts` and to `.env.example`, and nowhere else.
- Which target the run uses is `E2E_ENV` (`local` or `testing`). Local starts the apps itself; a
  deployed target is shared with other people, so it runs with fewer workers.
- Secrets (`OKTA_ADMIN_API_TOKEN`, the invitation key, the database URL) come from `.env`, and the
  mailbox sign-in from `.auth/` (`npm run mail:login`); they are never printed, logged or put in evidence.

## Writing a test

- **Title:** start with the test-case tags, `[MPL349-TC-12]` or `[MPL349-TC-02, 03, 12]`. The report
  (`npm run report:tc`) and the summary group results by these tags.
- **Screens:** use the page-object fixtures (`login`, `activation`, `recovery` from
  `support/fixtures.ts`), not raw `getByLabel(...)` calls spread over specs. A screen not yet
  moved to a page object stays as it is until its flow is next changed.
- **Signing in:** go through `support/auth`. The `signIn` fixture takes who is needed:
  `await signIn({ customer: email })` (local mock), `signIn({ realCustomer })` (real Okta, code read
  from the inbox) or `signIn({ staff: email })` (local staff mock). Session checks (`sessionStatus`,
  `signOut`) are in the same module. Do not write new sign-in steps in a spec: add them to `support/auth`,
  so a change of identity provider, or a temporary bypass, is made in one place.
- **Staff sign-in bypass (TEMPORARY):** while staff cannot sign in through Okta, use
  `signIn({ passwordUser: "admin" | "specialist" | "teamlead" })` (`support/auth/password.ts`): it
  signs in on the staff app's `/login/ba` (ADR-0009, local/dev/QA only) with the `E2E_PW_STAFF_*` users
  and keeps the session in `.auth/` for the rest of the run. Guard with `passwordLoginEnabled`
  (`SKIP_NO_PASSWORD_LOGIN`). It never types the password through a step that reports it. Remove it,
  `tests/ui/staff-password-signin.spec.ts` and the settings once Okta works for staff again.
- **Workflow runner flows** (`tests/ui/wf-runner-*.spec.ts`): staff screens through the `wfConsole`
  (Workflow Test Console) and `staffQueue` (dashboards, Assign owner drawer) fixtures. They write to
  the target: each run starts one onboarding named `Test Demo QA <n>`, the next number the console
  accepts as unused (`nextFreeCustomerName`). Serial with no retries, so a retry never starts a second
  one. Guarded by `workflowRunnerAvailable` (`SKIP_NO_WORKFLOW_RUNNER`; not local) and the password bypass.
- **Real customers:** `createActiveCustomer` creates an invited, activated customer in Okta and
  uses a user slot. The QA org allows 10 users and 4 are real people, so 6 are left for tests;
  `support/okta-slots.ts` cleans up during a run and `support/global-teardown.ts` removes the run's
  `+e2e-` aliases after it. Create one only where the test needs a real account.
- **Test addresses:** always `newInbox("<purpose>")` from `support/mailbox.ts`
  (`first.last+e2e-<purpose>-<id>@bounteous.com`; the QA Okta org accepts only `@bounteous.com`).
  Each is checked against Okta and the database before its first invitation. Guard tests that
  invite with `aliasEnabled` (`SKIP_NO_ALIAS`) and tests that read the mail with `mailboxEnabled`
  (`SKIP_NO_MAILBOX`).
- **Serial groups:** use `mode: "serial"` only when tests truly share state. One failure then skips
  the rest of the group, which hides results. Prefer independent tests.
- **Skips:** give the reason with a constant from `test-data.ts` (`SKIP_NO_...`). The summary groups
  skipped tests by reason, so a switch that is off is visible.
- **Waits:** wait for a visible condition, not a fixed time. A fixed wait is allowed only to
  space out requests the service rate-limits, and needs a comment saying so.
- **No personal data:** use test aliases (`support/mailbox.ts`) and generated passwords. Messages
  name an alias by its `+tag`, not the full address.

## Open defects

A test that shows an open defect starts with `knownDefect("MPL-1017", "what happens today")`.

- While the defect is open the test is expected to fail, so the run stays green.
- When the fix reaches the target the test passes unexpectedly and the run goes red. The summary
  lists it under "Defects that look fixed".
- Then set `E2E_FIXED=MPL-1017` (or `all`) to make it a normal test, and delete the `knownDefect`
  line once the ticket is closed.

## Running

```
npx playwright test                              # the target named by E2E_ENV in .env
E2E_ENV=local npx playwright test <file>         # local apps; E2E_WEB_PORT=5183 if 5173 is busy
npx playwright test --list                       # what would run, without running
npm run report:tc -- MPL349 1-38                 # results by test case for a ticket
npm run okta:cleanup                             # dry run; add -- --apply to remove old test users
npm run mail:login                               # once: lets the suite read the test mailbox
```

Do not run two Playwright suites at the same time against one target: they share the Okta user
limit and the mailbox. Slow tests (real waits of minutes) need `E2E_SLOW=true`.

## After a run

`test-output/summary.md` (also printed) shows totals, failures, open defects, defects that look
fixed, results per ticket and why tests were skipped. `playwright-report/` is the HTML report;
`allure-results/` feeds Allure. Evidence attached to Jira holds no passwords, codes, cookies,
tokens or test-inbox addresses.
