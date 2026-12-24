# storage-account

**Status:** written, not run yet (no plan against Azure so far). Used by `layers/40-platform`, once per storage account.

Built-in standards:

- StorageV2, TLS 1.2 minimum, no public blob access;
- shared-key access off for new accounts (the apps sign in with their managed identity), kept as-is on dev's
  imported account until switched off deliberately;
- firewall default Deny, allowed subnets/IPs from tfvars;
- containers created through the Azure control plane, so the firewall never blocks Terraform;
- `prevent_destroy` on the account and its containers, plus blob logs to Log Analytics.

- lifecycle rules (`lifecycle_rules`): blobs under a prefix move to a colder tier, then are deleted; one management
  policy per account.
