"""The permission codes the case service's staff-facing routes need (the same pairing the staff BFF
applies; proposed, pending product confirmation: ``mckesson_db.permission_matrix``)."""

from __future__ import annotations

# The onboarding settings are shared by every tenant, like the workflow definition: the
# Configurator's
# permission is the gate.
CONFIGURATOR = ("configurator.access",)
