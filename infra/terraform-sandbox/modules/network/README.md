# network

**Status:** applied in sandbox (24 Dec 2026); a fresh plan shows no changes. Used by `layers/30-network`.

A VNet with its subnets, a network security group and a route table per subnet, and the private DNS zones linked to
the VNet.

Built-in standards:

- subnets from a map (`purpose => { cidr, delegation, service_endpoints, ... }`), named `snet-<purpose>-<env>`;
- a network security group on every subnet, with rules from tfvars (explicit deny rules in sandbox);
- a route table on every subnet that asks for one (all of them in sandbox), so central egress (a firewall or NAT)
  later is a route change, not a rebuild;
- private DNS zones (PostgreSQL, Key Vault, Blob) linked to the VNet, with auto-registration off;
- subnets are separate resources, never inline in the VNet;
- VNet peerings are not managed.
