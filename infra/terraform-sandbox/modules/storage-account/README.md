# storage-account

**Status:** applied in sandbox (24 Dec 2026); a fresh plan shows no changes. Used by `layers/40-platform`, once per storage account.

Built-in standards:

- StorageV2, TLS 1.2 minimum, no public blob access;
- shared-key access off by default (the apps sign in with their managed identity);
- infrastructure (double) encryption (fixed at creation), blob versioning, and soft delete for blobs and
  containers (days from tfvars);
- firewall default Deny, allowed subnets/IPs from tfvars. Portal-access IPs added by hand after deployment are kept
  (the module ignores changes to the IP list); the apps use the private endpoint (from `layers/40-platform`);
- containers created through the Azure control plane, so the firewall never blocks Terraform;
- lifecycle rules (`lifecycle_rules`): blobs under a prefix move to a colder tier, then are deleted. The same rule
  applies to **previous versions** (counted from when each version was written), so versioning does not keep data
  past the retention. One management policy per account;
- `prevent_destroy` on the account and its containers, plus blob logs to Log Analytics.
