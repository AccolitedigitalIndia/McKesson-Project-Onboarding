# 10-foundation settings for dev. Every value matches what is in Azure today (read 2026-11-30), so the import
# changes nothing but tags. Change a value here only on purpose, by pull request.

address_space = ["172.28.0.0/16"]

subnets = {
  # Empty today: the current cluster runs in an AKS-managed VNet. The rebuilt cluster goes here, and with it
  # the Microsoft.KeyVault and Microsoft.Storage service endpoints and a network security group.
  aks = {
    address_prefixes       = ["172.28.0.0/22"]
    network_security_group = false
  }

  db = {
    address_prefixes = ["172.28.4.0/24"]
    delegation = {
      service = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
    service_endpoints      = ["Microsoft.Storage"]
    network_security_group = false
  }
}

# The existing link from the PostgreSQL private DNS zone to this VNet (created with the server, hence the
# generated name). The zone's second link, to the current cluster's AKS-managed VNet, and that VNet's
# peering stay unmanaged: they go away with the current cluster.
postgresql_dns_link_name = "iovii4upjxvuw"

log_analytics_retention_in_days = 30
log_analytics_daily_quota_gb    = -1

# Off today. Turning it on cannot be undone: decide before changing.
key_vault_purge_protection_enabled   = false
key_vault_soft_delete_retention_days = 90

# The vault's IP allowlist as it is in Azure today. Add or remove IPs here, by pull request, never in the
# portal: the next apply would undo a portal change.
key_vault_allowed_ip_ranges = [
  "135.13.5.171/32",
  "106.222.248.111/32",
  "167.103.88.206/32",
  "136.226.231.23/32",
  "111.93.138.74/32",
  "136.226.252.199/32",
  "167.103.88.99/32",
  "45.127.46.241/32",
  "136.226.244.202/32",
]

# The current cluster's node subnet (AKS-managed VNet), so its apps can read secrets until the cutover.
# Remove after the current cluster is deleted.
key_vault_allowed_external_subnets = [
  {
    resource_group_name  = "MC_rg-mckesson-onboarding-account-dev_aks-mckesson-onboarding-dev_centralindia"
    virtual_network_name = "aks-vnet-14992725"
    subnet_name          = "aks-subnet"
  },
]

container_registry_sku = "Standard"
