# Question bank

How to use it: the headings are the **topics** of the coverage table. Pick the questions that the evidence has not answered, reword them with the real names from the repo (roles, routes, tables, workflow steps, pages), and ask them one topic per round, 1 to 4 per round, one dialog at a time (`asking-questions.md` of `team_new-work`), open before closed. A question with a conventional answer gets a recommended option and the evidence for it. An answer that raises "what if...?" is followed up before moving on. A topic that truly does not apply is marked `n/a (reason)`, not skipped silently.

Phrase to avoid: yes/no questions that hide the real answer ("Should it be fast?"), leading questions ("You want X, right?"), two questions in one, and jargon the developer did not use.

## 1. Problem and outcome (always first)

- What are you trying to achieve, and what happens today without it? Who feels the pain, and how do they work around it?
- What is the request behind this one? (Ask "why" up to three times: a requested solution often hides a different need.)
- What changes for the user when it is built? What would you see, in a demo, that you cannot see today?
- How will we know it worked? (A number, a time, an error that no longer happens, a step staff no longer do by hand.)
- Why now? A deadline, a customer commitment, a sprint goal, a release, a dependency?
- What happens if we do not build it, or build it later?

## 2. Users, roles and stakeholders

- Who uses it? Customer side: primary or secondary contact, the external teams (`external.licensing_compliance`, `external.accounts_payable`). Staff side: onboarding specialist or team lead, the department roles (`credit`, `mdm`, `gpo`, `technology`, `customer_success` lead and specialist), `bd.sales_ae`, administrator (`portal.admin`). Or a system.
- For each: what do they need to do, and what must they **not** be able to do?
- Does one user hold several roles or belong to several tenants (a contact with several sites)? What do they see then?
- Who decides this is right (Product, Credit, Compliance, Security, a customer), and who tests it? Is a sign-off still pending?
- Who is told, and how (email, task, notification), when it happens?

## 3. Scope and priority

- What is the smallest version that is useful on its own? What can wait for a second PR or a later sprint?
- Sort the wants: must, should, could, will not (this time). Which one would you cut first?
- What is explicitly **out of scope**, so nobody builds it by accident?
- Which customer archetypes does it apply to (`healthcare_network`, `gpo`, `independent_pharmacy`, `ltc_facility`, `other`)? All, or one first?
- Which environments (local, dev, QA, production)? Is it allowed in production now?

## 4. Scenarios and acceptance (use the hero customer)

- Walk me through it as Dr. Amit Patel's practice (Patel Ophthalmology), or as the staff member handling that case, from the first click to the last. What do they see and do at each step?
- Give a real example with real values (a case, a document, an amount, a date, a status).
- What are the other ways it can go (a second contact, a different archetype, an existing customer, a re-submission)?
- What happens when it **fails**: missing or wrong data, a timeout, a refused permission, a duplicate, a double submit, two people at once?
- What must the user see after each outcome (message, status, task, email)? Exact wording, if it matters.
- For each requirement: how would we check it by hand in two minutes? (This becomes the Given / When / Then.)

## 5. Workflow and cases

- Which part of the flow is this: which version and step (see the step-by-step playback page and the released workflow), which event starts it, which ends it?
- Does it add or change an event, a task, an action or a rule? Who gets the task (a department team lead, who then assigns it), and what is its title and type?
- Time: a service-level clock, a reminder, an expiry, an alert when a task stays unassigned?
- What if the event arrives twice, late, or before its case exists? Is it safe to repeat?
- Hold, cancel, release, re-open: how does it behave in each state? In a closed case?
- Does it need a **new workflow release** (the `WFR_*` flow) or only code? Does the Workflow Test Console need a new scenario?

## 6. Data and contracts

- What new information is kept? What already exists that should be reused? Which part is the **source of truth**?
- Which fields are personal or sensitive (names, contact details, DEA/NPI/licence numbers, financial data), and which classification do they carry (`public`, `internal`)?
- Who writes it and who reads it? How long is it kept? Can it be edited or deleted? What is audited?
- Does an existing row need a **backfill**? Is the change additive (safe to deploy before the code) or breaking? Is there a downgrade?
- Which API route, schema, event or message is new or changed (`api-types`, `shared-api`, `config.event_definition`)? Who calls it? Must old callers keep working?
- Settings that people will want to change without a deploy: code, a `config.*` table, or the onboarding settings in case-service?

## 7. Access, tenancy and security

- Which **permission** guards it: an existing code or a new one? Which roles get it, in production and in dev/QA/local (the two can differ)? Is any mapping still "proposed, pending sign-off"?
- Whose data is it (which tenant)? What does a user of the super tenant (McKesson) see, a Provider Solutions or SES lead, a department specialist, a customer contact? What must be a 404, not a 403?
- Must every change be **audited** (what changed, who, when)? Which routes change a value or a status?
- Does it touch sign-in, sessions, invitations or recovery? Does it differ between Okta, the Supabase bridge and the dev/QA password sign-in?
- Is there a way to abuse it (enumeration, a missing ownership check, a rate-limit gap, a file upload)? What is the worst thing a wrong caller could do?
- What is **never** to be logged or shown (PII/PHI, tokens, vendor error text)?

## 8. Integrations and external systems

- Does it call or receive from an outside system (NPI registry, DEA, DocuSign, Salesforce, Okta, email, a bank or credit service)? Which one, and who owns the contract with the vendor?
- Synchronous or asynchronous? What if it is down, slow, rate-limited or answers something unexpected? Who is told, and who retries?
- Real or simulated in dev and QA? Where do the credentials live (Key Vault, never the repo)?
- Is the call safe to repeat? What is the cost or limit per call?

## 9. User interface

- Which app and which screens (`web-customer` or `web-internal`)? Is there a design, a mock-up or a similar existing page to match?
- Which states: loading, empty, error, forbidden (the access-denied page with its reference), success, partially complete?
- What differs by role? What does each field, button and column show, and to whom?
- Wording and language; accessibility needs (keyboard, labels, contrast); small screens?
- What happens to a half-filled form, a back button, a refresh?

## 10. Quality attributes (non-functional)

- Volume and speed: how many cases, users, documents; what is "fast enough" in numbers; any limit on queries per request?
- Concurrency: two staff on one case, a double click, a retry; what must never happen twice?
- Failure and recovery: what must survive a restart or a redeploy? What can be lost?
- Observability: which events and log lines tell us it worked or failed (without PII)? Who looks at them? Does an alert fire?
- Compatibility: browsers, existing data, older API callers, other services in flight.
- Compliance: anything about healthcare data handling, retention or audit that a reviewer will ask?

## 11. Rollout, environments and operations

- In what order must things land (migration before code, schema before callers, one service before another)?
- Behind a switch? Which setting turns it on, and per environment?
- How do we **undo** it if it goes wrong (downgrade, flag off, revert)?
- Does production need a manual step (a seed, a role mapping, a secret, a Key Vault entry, a Helm value)? Who does it?
- What do we check after the deploy (the post-deploy check, a smoke test, a dashboard)?

## 12. Testing and verification

- How will QA prove each acceptance criterion? Which data and which users does the test need (seed users, the hero customer)?
- Which tests exist already for this area, and which behaviour is not covered today?
- What can be checked locally (Workflow Test Console, `start-wfc`) and what only in dev or QA?
- What would a failing test look like for the riskiest requirement?

## 13. Docs and communication

- Which published pages change (`docs/public`: component diagram, how a case runs, data model, playback)? Is an ADR needed or superseded?
- Does staff need a note, a runbook change, a training line, a release note, a customer notice?
- Who must be told before it ships?

## 14. Dependencies, constraints, assumptions and risks

- What must exist first? Is another ticket, PR or branch changing the same area right now (the history scout's list)?
- Who owns each dependency, and is it a person we can ask this week?
- What are we assuming that nobody has confirmed? Who can confirm it, and by when?
- What is the biggest risk (technical, legal, a deadline, a customer)? What would we do about it?
- Is there a fixed date, budget or team constraint that shapes the scope?

## 15. Existing behaviour and conflicts

- The repo already does X (with the path). Should the new behaviour **replace**, **extend** or **sit beside** it?
- Is there data or a flow in use today that the change would break or have to migrate?
- Two sources disagree (page versus code, ADR versus code). Which one is right, and should the other be fixed in this work or logged as a gap?

## Closing checks (ask last, always)

- Is there anything we have not talked about that would surprise you if it were missing or different?
- Reading the requirements back: is anything here **not** what you want, or more than you want?
- Who else should see this plan before it is built?
