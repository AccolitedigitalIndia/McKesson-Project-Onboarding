import { Card } from "./consoleParts";

// The "Read me" tab: what the console is, how to try it, what is simulated.
export function ConsoleReadme() {
  return (
    <div className="max-w-4xl text-sm leading-6">
      <Card title="What this is">
        <p>
          The Workflow Test Console is a <b>development screen for the workflow runner</b>. The
          runner holds one workflow controller: for each onboarding it reads the current state,
          works out which facts are true, starts the steps they allow, and queues the actions (a
          task, a call, a notice). This screen starts onboardings, shows where each one stands, and
          fires events at them, the way the real screens and outside systems would.
        </p>
        <p className="text-error-text mt-2">
          <b>It sends real events to the runner and shows real onboardings.</b> Use it for
          development and testing only, never where real customers are. It exists only where the
          staff BFF has <code>WF_RUNNER_UI=true</code> and the runner has{" "}
          <code>WORKER_CONSOLE_API=true</code> (the BFF serves it at <code>/wfr</code>), for staff
          who may manage roles or hold the wf_runner role.
        </p>
      </Card>
      <Card title="Try it">
        <ol className="list-decimal pl-5">
          <li>
            <b>Start an onboarding.</b> Open <i>Start an onboarding</i>, check the opportunity id,
            customer type and contact, and press <i>Fire start event</i> (event E01).
          </li>
          <li>
            <b>Look at it.</b> <i>Workflows</i> opens on the new onboarding: the steps started, the
            scheduled events, the tasks, and the documents the started steps need.
          </li>
          <li>
            <b>Move it on.</b> Complete the tasks in <i>User&apos;s Queue</i>, and answer the rows
            in <i>Needs your choice</i>: each raises its event. The page reloads a moment later.
          </li>
          <li>
            <b>Follow it.</b> <i>Inbox</i> shows the events received; <i>Outbox</i> the actions the
            controller decided on and whether each was sent. A dead letter can be retried.
          </li>
        </ol>
      </Card>
      <Card title="The tabs">
        <ul className="list-disc pl-5">
          <li>
            <b>Read me</b>: this page.
          </li>
          <li>
            <b>Workflows</b>: a picker for the onboardings; for the one chosen, the steps started,
            scheduled events, outside events you can play, the tasks, and the documents.
          </li>
          <li>
            <b>Start an onboarding</b>: the start event form, with child sites and a duplicate check
            on the Salesforce Account ids.
          </li>
          <li>
            <b>Inbox</b> and <b>Outbox</b>: events received and actions decided on.
          </li>
          <li>
            <b>Action Register</b>: the actions the controller created for the chosen onboarding,
            with how far each got; a failed one can be retried. The steps ticked in Workflows filter
            it.
          </li>
          <li>
            <b>Configurator Engine</b>: edit the workflow definition (steps, facts, handoff
            milestones) in a draft, then validate, approve and publish it. It needs the configurator
            permission of the workflow runner.
          </li>
        </ul>
      </Card>
      <Card title="Edge cases to try">
        <ul className="list-disc pl-5">
          <li>
            A file name containing <code>virus</code> fails the scan; one containing{" "}
            <code>bad</code>, <code>fail</code> or <code>blurry</code> fails the document check.
          </li>
          <li>
            A HIN is found or not found by the simulated HIBCC depending on the last digit of the
            customer code (odd: found).
          </li>
          <li>
            The <i>+ days</i> buttons of the scheduled events pull them closer and deliver what is
            due.
          </li>
        </ul>
      </Card>
      <Card title="What is simulated">
        <ul className="list-disc pl-5">
          <li>
            The upload, the virus scan and the document check, some adapter operations (lookups),
            the invitation and the notices are simulated; the purple <i>mock</i> tags say where.
          </li>
          <li>
            Time arrives as events. Nothing polls for due events locally: the <i>+ days</i> buttons
            deliver them.
          </li>
        </ul>
      </Card>
    </div>
  );
}
