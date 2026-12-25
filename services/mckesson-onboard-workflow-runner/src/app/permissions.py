"""The permission codes the worker's routes need, the same pairings the staff BFF applies (they are
proposed, pending product confirmation; ``mckesson_db.permission_matrix``)."""

from __future__ import annotations

# Who may read the task queues, and who may act on a task, an action or a document.
VIEW = ("queue.view_own", "queue.view_team", "case.view_cross_team")
ACT = ("document.review", "signoff.business_unit", "task.reassign", "validation.override")
RETRY = ("task.reassign", "validation.override")
# The Runner (events, clock, ...): a development and demo tool, for administrators
# and for the system.wf_runner role. WFRUNNER_0001 creates that permission in dev and QA only.
# The staff API lists the same two codes (RUNNER_PERMISSIONS, routes/wf_runner.py): keep equal.
RUNNER = ("roles.manage", "wf_runner.access")
# Edit and publish the department case views: the administrator's permission (as for the Runner).
CASE_VIEW_MANAGE = ("roles.manage",)
# Hold and cancel a case: the Team Lead's (PERM_0002); a case action needs the code of its action.
HOLD = ("case.hold",)
CANCEL = ("case.cancel",)
CASE_ACTION = ACT + HOLD + CANCEL
# A task answer that raises one of these events also needs the code of the same action elsewhere:
# the release is "Start onboarding" (CCD_0002), the assignment is "Assign owner". A cancel answer
# has no code here: roles that are offered it do not hold case.cancel, so the task's role decides.
# The staff API lists the same pairs (EVENT_PERMISSION, cases/tasks.py): keep equal.
ANSWER_EVENT_PERMISSION = {
    "command_center.case.released": "case.release",
    "command_center.case.assigned": "task.reassign",
}
