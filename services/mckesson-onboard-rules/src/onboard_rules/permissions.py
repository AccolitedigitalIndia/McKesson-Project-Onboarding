"""The permission codes the rule routes need (read from the database on every call).

PROPOSED, pending product confirmation (like ``mckesson_db.permission_matrix``):

* ``rules.edit`` already exists (migration 0008 gave it to ``portal.admin``): the AUTHOR. Creates,
  edits, deletes and submits drafts.
* ``rules.review`` is NEW and not seeded anywhere yet: the REVIEWER. Approves or rejects a
  submitted change (never the person's own: the service also compares user uids).

Either one may read rules, the catalog and run the validation checks. Until a migration creates
``rules.review`` and maps it to a role, nobody can approve (deny by default).
"""

from __future__ import annotations

AUTHOR = ("rules.edit",)
REVIEW = ("rules.review",)
VIEW = ("rules.edit", "rules.review")
