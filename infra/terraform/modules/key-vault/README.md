# key-vault

**Status:** written, not run yet (no plan against Azure so far). Used by `layers/10-foundation`.

Built-in standards:

- RBAC authorization (no access policies), Standard SKU, soft delete;
- purge protection from tfvars (on for new vaults; on dev's existing vault only after an explicit decision, as it
  cannot be turned off);
- firewall default Deny: allowed IPs and subnets come from tfvars, never from the portal;
- audit logs to Log Analytics (diagnostic setting, `diagnostics_enabled`);
- `prevent_destroy`.

Never stores secret values. Terraform creates the vault and grants access; people or the pipeline write the secrets.
