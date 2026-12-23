# McKesson Customer Onboarding: design documents

Start with **1.Overall / 1.Solution_Component_Diagram.html**: the components of the whole solution, how they connect and what each one is responsible for. Click a box to see what it is linked to.

The folders are numbered in the order to read them: the whole solution, then how people get in, then how the workflow runs, then the data.

## 1.Overall

| Page | What it shows |
| --- | --- |
| `1.Solution_Component_Diagram.html` | The whole solution: users, apps, services, platform and outside systems. Click a box to highlight what it is linked to. A table lists each component with its code folder, what it does and the data it owns |
| `2.Component_Details.html` | One component at a time: pick it from a list to see what calls it, what it calls and where its code is |

## 2.User_Flows

No page is published here at the moment: the flow pages are kept in `docs/TODO` until they are reviewed for public reading.

## 3.Workflow_Engine

Read 1 to 5 in order. The numbered pages have the same strip of links at the top.

| Page | What it shows |
| --- | --- |
| `1.WF_Engine_Component_Diagram.html` | The parts of the workflow runner and what each talks to. Click a box |
| `2.How_A_Case_Runs.html` | The path of one event, step by step: duplicates, order, the queues, hold and resume, a worked example, what is built and what is mocked |
| `3.Temporal_Vs_Rule_Engine.html` | What Temporal does, what the rule engine does, why they are kept apart, and how one evaluation runs message by message |
| `4.Facts_Steps_And_Rules.html` | Facts, steps and rules in plain language, with the real steps, facts and four real rules |
| `5.Duplicate_And_Out_Of_Order_Events.html` | Proposed design, for review: the two problems of events that are sent twice or arrive before their case, what the runner does today, and the fix for each (a duplicate rule in the event type's configuration; link on arrival and expire visibly) |
| `Z_Workflow_Engine_Full_Design_Reference.html` | The full design record the other pages come from: architecture, decisions, Temporal plan (kept as a reference; the deployment tab is not published) |
| `0.Step_By_Step_Playback_For_All_Teams.html` | An animated, step-by-step playback of the workflow for every team (client, product, dev, QA) to check they share the same understanding |

## 4.Database_And_Models

| Page | What it shows |
| --- | --- |
| `1.ER_Diagram.html` | How the tables link. Pick a view: core tables, all schemas by table name, or every table of one schema. Click a box to highlight what it is linked to |
| `2.Data_Model.html` | All 71 tables in 4 schemas, with columns, keys and relations (pick a table) |

## Notes

- This folder (`docs/public`) is published at `/public-docs/` of the staff site in **dev and QA only**, with no sign-in. Put nothing in it that must not be public.
- The "Code base" links on the diagrams go to the `dev` branch on GitHub and need access to that repository.
- A page marked "to be confirmed" has a statement the authors of that part have not checked yet.
