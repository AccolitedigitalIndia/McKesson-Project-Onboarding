# monitoring

**Status:** written, not run yet (no plan against Azure so far). Used by `layers/10-foundation`.

The Log Analytics workspace every other module sends diagnostics to. Retention and daily cap from tfvars (30 days
and no cap in dev and QA, as dev has today).

Not here: the Container Insights data collection rule (with the cluster, in `modules/aks`). Not built yet: an
action group and alerts (dev's current CPU and memory alerts belong to the current cluster; who receives alerts
is not decided) and Application Insights (ADR-0005 names Dynatrace as the sink).
