/* The change log of the Workflow v2 flow pages. Newest entry first. Add an entry for every change round; edit it here only. */
window.WF_LOG=[
 {
  "date": "10 Dec 2026",
  "title": "Flow v2.1: review of Steps 1 and 2",
  "source": "The call \"Deep-dive into workflow\" (Carlos de la Fuente, Ranjani Krishna, Mehzabeen Malik), plus the shell account timing confirmed afterwards. Items still undecided are in the Open Items tab. The earlier flow stays in the Flow tab.",
  "rows": [
   [
    "1",
    "Step 1",
    "Did every source answer? (decision)",
    "Removed as a separate decision. Carlos: it looks redundant. It is now the wording of the join: a source that times out (60 s, one retry) marks the case not enriched and the flow goes on.",
    "Call, 29:57 to 30:29"
   ],
   [
    "2",
    "Step 1",
    "Readiness flag (decision with two outcomes)",
    "Now an event, \"lookups done, ready for Sales review\". Both outcomes went to Sales anyway. The result (ready, or the missing and conflicting fields) travels with the event. Carlos: it is not just a flag, something has to be triggered.",
    "Call, 30:29 to 31:03"
   ],
   [
    "3",
    "Step 1",
    "Sales review of what was found",
    "Always raised (Ranjani: \"regardless\"; Mehzabeen checked the engine and it already does). New: the task shows a comparison of the opportunity data and each source, with matches, differences and new values highlighted. Mehzabeen is building the screen this sprint. The three outcomes stay: release, correct and rerun the lookups, cancel.",
    "Call, 31:23 to 36:03"
   ],
   [
    "4",
    "Step 1",
    "Contact email check (valid business email, not a duplicate)",
    "No restriction for release 1. A free-domain email no longer stops the release and the loop back to Sales is gone. The 9 Dec engine behaviour (stop on a free domain) has to be removed. Configurable later. The customer is to confirm it stays that way.",
    "Call, 37:28 to 39:12"
   ],
   [
    "5",
    "Step 1",
    "Shell account: one MDM task, with the timing open (when the case is released, or when the intake is complete)",
    "Decided: the shell account request goes out together with the customer invitation, when Sales releases the case. It no longer waits for the intake. It is now three parts, in order: the event \"shell account requested\", the MDM task to create the account in SAP, and, only after that task is done, the event \"shell account number received\", from the UI or from the upstream integration. The engine records the value in the database either way. MDM then steps away and its clock stops.",
    "Call, 12:42 to 21:12 and 41:17 to 42:36. Timing confirmed after the call"
   ],
   [
    "6",
    "Step 2",
    "Result of the invite call",
    "Reworded: \"Does the invitation service accept the request?\". Carlos found the old wording odd.",
    "Call, 40:16"
   ],
   [
    "7",
    "Step 2",
    "48 hours without activation",
    "The system first sends the reminder email through Okta, then the task for the Onboarding Specialist. Before there was only the task.",
    "Call, 43:47 to 43:54"
   ],
   [
    "8",
    "Step 2",
    "72 hours",
    "Reworded to say the link is locked out. Resend or terminate stays.",
    "Call, 44:01 to 44:15"
   ],
   [
    "9",
    "Step 2",
    "Bounced invitation",
    "Unchanged routing (Onboarding Specialist, then Step 2 restarts). The specialist calls the salesperson if needed. The 9 Dec definition says team lead: Q6.",
    "Call, 44:22 to 45:08"
   ],
   [
    "10",
    "Step 2",
    "Welcome phone call",
    "Not in the workflow. Noted on the invite node.",
    "Call, 40:16 to 40:41"
   ],
   [
    "11",
    "Step 5",
    "Start of the functions",
    "No longer waits for every document. Each function starts when its own data (and documents) are ready. Credit documents can be in while the intake is still open. Q3.",
    "Call, 24:51 to 25:45"
   ],
   [
    "12",
    "Step 5",
    "MDM",
    "Called a second time and last: Credit green, GPO enrollment done, pricing loaded. Before it did not wait for GPO. It can finish earlier in practice: Q7. GPO still needs the shell account number. Credit depends on nothing. The Step 6 gate is unchanged.",
    "Call, 19:48 to 23:50"
   ],
   [
    "13",
    "Step 5",
    "Technology and Customer Success",
    "Unchanged (non-blocking tasks) but marked TBD: Carlos says Customer Success gets maybe nothing and Technology is a handoff. Q8.",
    "Call, 1:22 to 5:19"
   ]
  ],
  "notes": "Not in the flow (backlog): in-app case notes with an @name highlight and later tagging with an in-app notification (Mehzabeen is doing the notes for the pilot); an email alert for a user who does not log in (for example Sales when credit is declined); the Jira acceptance criteria will be written from the workflow."
 }
];
