# monitoring

**Status:** applied in sandbox (24 Dec 2026); a fresh plan shows no changes. Used by `layers/40-platform` (the environment's workspace) and `layers/10-shared-data` (the shared non-prod
workspace).

A Log Analytics workspace that the other modules send diagnostics to. Retention and daily cap from tfvars (30 days
and no cap in sandbox).

Optional action group: created only when `alert_emails` is set (label => address), so no addresses are needed in
code until a distribution list is agreed. Layers that define alerts create them only when `alert_emails` is set
(decided from the input, which is known at plan time).

Not here: the Container Insights data collection rule (with the cluster, in `modules/aks`) and Application
Insights (ADR-0005 names Dynatrace as the sink).
