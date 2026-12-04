# network

**Status:** written, not run yet (no plan against Azure so far). Used by `layers/10-foundation`.

A VNet with its subnets, one network security group per subnet, and the private DNS zones linked to the VNet.

Built-in standards:

- subnets from a map (`purpose => { cidr, delegation, service_endpoints }`), named `snet-<purpose>-<env>`;
- a network security group on every subnet, with rules from tfvars (`network_security_group = false` skips it:
  dev's existing subnets have none, and adding one is a deliberate change, not part of the import);
- private DNS zones (PostgreSQL, and later private endpoints) linked to the VNet, with auto-registration off;
- subnets are separate resources, never inline in the VNet, so an imported VNet keeps its subnets;
- VNet peerings are not managed (dev's only peering belongs to the current cluster).
