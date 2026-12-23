# onboard-jobs

Scheduled jobs for the McKesson backends (MPL-1172). A job is a plain async function. `run_job` runs it and records
the run in `onboard.job_run` (when it ran, whether it worked, how it failed). **What starts a run is separate**: a
**Temporal Schedule**, created by the workflow runner's worker (see "Scheduling"). The same `run_job` is behind a
command line, for a run by hand:

```
python -m onboard_jobs list                    # the names of the jobs
python -m onboard_jobs run inactive_users      # run one now and record it (needs DATABASE_URL and the job's settings)
```

The package is installed in the workflow-runner image, so a run by hand is
`kubectl exec deploy/workflow-runner -- python -m onboard_jobs run inactive_users`. A run by hand next to a scheduled
one is allowed: each run has its own row and its own report rows, and neither closes the other (see the "abandoned" rule
below). They only do the same work twice.

Exit codes: `0` the run succeeded, `1` it failed (recorded and logged) or could not be recorded, `2` the command or
`DATABASE_URL` is wrong (nothing ran, nothing recorded).

## The first job: `inactive_users`

Lists the users who have not signed in for `INACTIVE_USER_DAYS` days, into `onboard.inactive_user_report_item`
(one row per user per run). **It deactivates nobody.** Sales Ops or the Onboarding team read the report and decide;
deactivating keeps the account (user-service `DELETE /users/{uid}` sets `status = 'disabled'`, the row stays).

| Rule                                                                                                                                              | Where                |
| ------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------- |
| A user is idle since their last sign-in (`user.last_login_at`), or since the account was created if they never signed in                         | `inactive_users.py`  |
| Listed when `active` or `invited` and idle for **more than** the limit (exactly 90 days is not listed; 90 days and a second is)                    | `inactive_users.py`  |
| Not listed: `disabled` (already deactivated), `pending_approval` (not invited yet)                                                                 | `LISTED_STATUSES`    |
| The limit is `INACTIVE_USER_DAYS`, a whole number of at least 1. **No default in code**: unset or invalid fails the run (recorded as `JobConfigError`) | `settings.py`        |
| Each row has the user's state at the run (`user_status`), `inactive_since` and `days_inactive` (whole days at the run's start)                     | the report table     |

An invitation never accepted counts from when the user was created (that is when the invitation is sent), so
"invited for 100 days" shows as `user_status = invited`, `days_inactive = 100`. `GET /users/inactive` in user-service
is the live query behind the same idea (active users only); the job's rows are the report of a given run.

## Configuration (environment)

| Variable             | Needed by           | Meaning                                                              |
| -------------------- | ------------------- | -------------------------------------------------------------------- |
| `DATABASE_URL`       | every job           | the PostgreSQL database (the runner's own `DATABASE_URL`) |
| `INACTIVE_USER_DAYS` | `inactive_users`    | days without a sign-in; change it in the runner's values (`values-workflow-temporal-dev.yaml`) |
| `INACTIVE_REPORT_KEEP_DAYS` | `inactive_users` | how long the report rows of earlier runs are kept (default 30); older ones are deleted at the start of the next run |

## What a run records

`onboard.job_run`: `job_name`, `status` (`running` → `succeeded` or `failed`), `started_at`, `finished_at`,
`error_type`, `result` (counts, e.g. `{"days": 90, "listed": 12, "pruned": 0}`).

- A failure stores the exception **class** only. A message can carry personal data; the trace is in the log
  (`job_run_failed`).
- A failed run does not stop the next one: the next scheduled time runs the job again. It is not retried in a loop.
- A run cancelled (the activity timed out, or the worker is stopping) is recorded as `failed` with
  `error_type = 'cancelled'`, and the cancellation goes on.
- A run still `running` at the next start that began **more than an hour ago** was cut off (a killed pod): it is closed
  as `failed` with `error_type = 'abandoned'`. A younger one may be alive (a run by hand next to a scheduled one) and is
  left alone. Closing a run only changes a row that is still `running`: a run closed as abandoned that then finishes late
  does not overwrite that (it logs `job_run_lost`).
- If the run cannot be closed (the database went away after the job wrote its rows) the error is raised and logged as
  `job_run_unrecorded` with the run id; the row stays `running` until the next start closes it.
- The report keeps its size bounded: at the start of a run, the rows of runs older than `INACTIVE_REPORT_KEEP_DAYS` go.
  The `job_run` rows stay (a few rows a day). Each of the two statements (the delete and the `INSERT ... SELECT`) has its own
  6-minute statement timeout (the runner's connection stops a statement after 30 seconds) and scans `onboard.user` without an index on the dates:
  fine for a nightly run; add an index if the table grows by orders of magnitude. It holds one connection of the
  runner's pool (five by default) for as long as the scan takes.

Log events (ADR-0005): `job_run_started`, `job_run_succeeded` (the counts under `counts`), `job_run_failed`,
`job_run_cancelled`, `job_run_succeeded_late`, `job_run_abandoned`, `job_run_lost`, `job_run_unrecorded`,
`job_run_start_failed`,
`job_not_found`, `job_not_configured`, `job_run_not_recorded`; in the runner `scheduled_job_unknown`,
`scheduled_job_refused`, `scheduled_job_timed_out`, `job_schedule_ensured`, `job_schedule_failed`,
`scheduled_jobs_flag_unrecognised`. No user data is logged; the report rows are written by
one `INSERT ... SELECT` inside the database.

## Add a job

1. A function `async def run(ctx: JobContext) -> Mapping[str, int]` in its own module (`ctx.factory` opens sessions,
   `ctx.now` is the run's start, `ctx.env` the settings, `ctx.run_uid` the run). Return counts only.
2. One line in `registry.py`.
3. Read its settings from `ctx.env` and raise `JobConfigError` when one is missing: the run is then recorded as failed.
4. A line in `all_job_schedules` (`services/mckesson-onboard-workflow-runner/src/app/temporal/scheduled_jobs.py`) with
   its cron and a setting for it, and a test in `itests/`.

## Scheduling: Temporal (the workflow runner)

The jobs run in the workflow runner's worker (ADR-0010, `infra/devops/docs/temporal-operations.md`). All of it is in
`services/mckesson-onboard-workflow-runner/src/app/temporal/`:

| Piece                                            | What it does                                                                                       |
| ------------------------------------------------ | -------------------------------------------------------------------------------------------------- |
| `scheduled_jobs.py` `ensure_job_schedules`       | each time the worker connects: creates the Schedule `job-inactive-users`, or updates it keeping a pause made in the UI, or deletes it when jobs are off |
| `workflows.py` `ScheduledJobWorkflow`            | one run of one job: calls the activity with the job's name, one try, fails when the job fails      |
| `job_activities.py` `run_scheduled_job`          | calls `onboard_jobs.runner.run_job` within a 14-minute budget: the run is recorded in `onboard.job_run` exactly as by hand |

- **Off unless switched on**: `SCHEDULED_JOBS_ENABLED=true` on the runner (set in `values-workflow-temporal-dev.yaml`),
  with `INACTIVE_USERS_CRON` (UTC, five fields, checked when the runner starts; default `0 2 * * *`: **once a day at
  02:00 UTC**, decided with the team) and `INACTIVE_USER_DAYS`. Needs the `JOBS_0001` migration.
  **`false`, set on purpose, is a real off switch**: the runner deletes the Schedule if it exists, and a tick that still
  reaches it fails with `JobsOff` (no run row). With the flag **not set** the runner touches no Schedule and sends nothing
  to Temporal (QA, prod, a developer's runner). Turning it on again creates a new Schedule. **To remove a Schedule that
  exists, set `false` once and roll out, then unset it**: going from `true` straight to unset leaves the Schedule, and
  every tick then fails with `JobsOff`. Anything other than `true`/`false` (`0`, `no`) counts as not set and logs
  `scheduled_jobs_flag_unrecognised`.
- **Overlap policy `SKIP`**: a tick that finds the job still running is dropped.
- **One try per tick**: Temporal does not retry a failed job inside a tick. The failure is in `job_run` and in the
  Temporal UI (the workflow `job-inactive-users-<time>` fails); the next tick runs the job again (AC2).
- **Pause / run now**: in the Temporal UI (`/temporal` on the staff host), Schedules > `job-inactive-users`. A paused
  Schedule stays paused across runner restarts and deploys. An edit to its cron or action in the UI does **not** survive
  the next connect: the settings win.
- **A job that runs too long**: the activity gives the job 14 minutes and then cancels it, which records the run as
  `failed` / `cancelled` and fails the tick (`JobTimeout`). The workflow's own limit (15 minutes) is longer on purpose:
  a Python activity without a heartbeat is not stopped by it.
- **Failing to create the Schedule** (server permissions, a server that does not answer within 30 seconds) is logged as
  `job_schedule_failed` and does not stop the worker: the cases come first. Look for that line if no Schedule appears.
- **Rolling the runner back** to an image without `ScheduledJobWorkflow`: the Schedule stays in Temporal and its ticks
  start a workflow the old worker cannot run. Pause or delete `job-inactive-users` in the Temporal UI first.
- **`job_run` stays the record** that staff read for "did it run, did it fail": Temporal's history is for operators, and
  is not kept as long. One gap: if the database is down at the start of a tick, no row is written (the failure is in the
  log and the Temporal UI only), so a missing day in `started_at` is the trace of it.
- **A missed tick is not replayed**: a tick that could not start within an hour of its time (the server or the worker was
  down) is dropped, so an outage of three days does not start three runs when it ends.

To move a job to its own worker or namespace later, register `ScheduledJobWorkflow` and `JobActivities` on that
worker; the job code does not change.

## Not built yet (the rest of MPL-1172)

- The report API and screen for staff (AC4): an endpoint on `bff-internal` (permission to be agreed) over
  `inactive_user_report_item` for the latest successful `job_run`, and the page in `web-internal`. Until then the
  report is read from the table.
- Deactivating from the report (AC5) is user-service `DELETE /users/{uid}` and exists; the screen's button does not.
- Switching the job on in QA and production (it is on in dev only).
- Retention of old `job_run` rows (a few a day; the report rows are pruned, see above).

## Tests

```
pnpm test:jobs        # tests/: no database
pnpm test:jobs:int    # itests/: needs TEST_DATABASE_URL, a throwaway database (see itests/test_runner.py)
pnpm typecheck:jobs
```

The Temporal side is tested in the runner: `tests/test_temporal_scheduled_jobs.py` (no server) and
`itests/test_temporal_scheduled_jobs.py` (a real Schedule fires and the run is recorded; needs a database and a
Temporal dev server, see its docstring).
