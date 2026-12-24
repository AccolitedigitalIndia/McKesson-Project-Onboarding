# postgresql-flexible

**Status:** applied in sandbox (24 Dec 2026); a fresh plan shows no changes. Used by `layers/10-shared-data` (the shared non-prod server; each environment gets its own databases).

Built-in standards:

- two private access modes: **private endpoint** (public access off, no delegated subnet; the endpoint and its DNS
  zone are made by each environment's `layers/40-platform`, so one server serves several VNets; used here), or
  **VNet integration** (`delegated_subnet_id` + `private_dns_zone_id`);
- version, SKU, storage (auto-grow from tfvars), backup retention, high availability and maintenance window from
  tfvars;
- databases from a map (sandbox: `onboard_sandbox`, `temporal_sandbox`, `temporal_visibility_sandbox`);
- server parameters from a map (sandbox: allowed extensions, `shared_preload_libraries` with `pgaudit`,
  `pgaudit.log`). Changing `shared_preload_libraries` restarts the server;
- admin password through a write-only attribute, from `TF_VAR_postgresql_administrator_password`, so it is never
  stored in state. A new server (`administrator_login` set) must also set `administrator_password_version`;
- sign-in methods from settings: `password_auth_enabled` and `active_directory_auth_enabled` (both on in sandbox),
  with `tenant_id`. An optional Entra administrator (`entra_administrator`: object id, name, type) is created when
  set; none in sandbox (no groups or people in code);
- `prevent_destroy`, plus diagnostic settings to Log Analytics.

The `azurerm` 5.x provider supports PostgreSQL 18.
