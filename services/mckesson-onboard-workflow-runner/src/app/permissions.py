"""The permission codes the worker's routes need, the same pairings the staff BFF applies (they are
proposed, pending product confirmation; ``mckesson_db.permission_matrix``)."""

from __future__ import annotations

# Who may read the task queues, and who may act on a task, an action or a document.
VIEW = ("queue.view_own", "queue.view_team", "case.view_cross_team")
ACT = ("document.review", "signoff.business_unit", "task.reassign", "validation.override")
RETRY = ("task.reassign", "validation.override")
# The workflow definition is shared by every tenant: draft, edit, approve and publish.
CONFIGURATOR = ("configurator.access",)
# The Runner (events, clock, configurator, ...): a development and demo tool, for administrators
# and for the system.wf_runner role. WFRUNNER_0001 creates that permission in dev and QA only.
# The staff API lists the same two codes (RUNNER_PERMISSIONS, routes/wf_runner.py): keep equal.
RUNNER = ("roles.manage", "wf_runner.access")
# Edit and publish the department case views: the administrator's permission (as for the Runner).
CASE_VIEW_MANAGE = ("roles.manage",)
