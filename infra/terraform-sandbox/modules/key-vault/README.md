# key-vault

**Status:** applied in sandbox (24 Dec 2026); a fresh plan shows no changes. Used by `layers/40-platform`.

Built-in standards:

- RBAC authorization (no access policies), Standard SKU, soft delete (retention from tfvars);
- purge protection from tfvars (off in sandbox only, so the vault can be rebuilt under the same name; on for dev,
  QA and production: it cannot be turned off once on);
- firewall default Deny; public network access from tfvars; allowed IPs and subnets from tfvars. Portal-access IPs
  added by hand after deployment are kept (the module ignores changes to the IP list); the apps use the private
  endpoint (`modules/private-endpoint`, from `layers/40-platform`);
- audit logs to Log Analytics (diagnostic setting, `diagnostics_enabled`);
- `prevent_destroy`.

Never stores secret values and grants no access to people or groups. Terraform creates the vault; workload
identities get their roles in `layers/50-cluster`; people or the pipeline write the secrets.
