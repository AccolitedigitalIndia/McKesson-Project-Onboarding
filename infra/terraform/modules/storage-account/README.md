# storage-account

**Status:** written, not run yet (no plan against Azure so far). Used by `layers/20-data`, once per storage account.

Built-in standards:

- StorageV2, TLS 1.2 minimum, no public blob access;
- shared-key access off for new accounts (the apps sign in with their managed identity), kept as-is on dev's
  imported account until switched off deliberately;
- firewall default Deny, allowed subnets/IPs from tfvars;
- containers created through the Azure control plane, so the firewall never blocks Terraform;
- `prevent_destroy` on the account and its containers, plus blob logs to Log Analytics.

Not built yet: lifecycle rules (e.g. move the Okta archive to Cold, then delete after N days). Dev has none today.
