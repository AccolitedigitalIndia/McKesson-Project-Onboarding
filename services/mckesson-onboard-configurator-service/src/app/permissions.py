"""The permission codes the service's routes need (``mckesson_db.permission_matrix``)."""

from __future__ import annotations

# The workflow definition is shared by every tenant: draft, edit, approve and publish.
# One permission covers read, edit, approve and publish: that is the current product rule and no
# finer codes are planned. What keeps one person from doing it all is not a permission: the
# database refuses an approval by the author of the draft (author != approver), see
# ``ConfiguratorRepository.approve``. Do not add permission codes without a product decision.
CONFIGURATOR = ("configurator.access",)
