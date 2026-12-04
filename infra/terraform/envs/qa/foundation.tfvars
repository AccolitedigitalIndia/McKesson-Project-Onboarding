# 10-foundation settings for QA, built from scratch. Same shape as dev, but with the standards dev does not
# have yet: a network security group on every subnet, and the cluster subnet allowed into Key Vault and
# storage through service endpoints.

# Dev uses 172.28.0.0/16. Ranges must not overlap, or later peering or VPN access is blocked.
address_space = ["172.29.0.0/16"]

subnets = {
  aks = {
    address_prefixes  = ["172.29.0.0/22"]
    service_endpoints = ["Microsoft.KeyVault", "Microsoft.Storage"]
    # The ingress takes HTTP and HTTPS from the internet (the Helm chart serves both). Azure's default
    # rules cover traffic inside the VNet and the load balancer's health probes.
    security_rules = [
      {
        name                    = "allow-ingress-http-https"
        priority                = 100
        direction               = "Inbound"
        access                  = "Allow"
        protocol                = "Tcp"
        source_address_prefix   = "Internet"
        destination_port_ranges = ["80", "443"]
        description             = "Internet to the cluster's ingress"
      },
    ]
  }

  db = {
    address_prefixes = ["172.29.4.0/24"]
    delegation = {
      service = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

log_analytics_retention_in_days = 30
log_analytics_daily_quota_gb    = -1

# On for new vaults. Cannot be turned off later.
key_vault_purge_protection_enabled   = true
key_vault_soft_delete_retention_days = 90

# Same list as dev's vault: the same people write the secrets. Add your current IP here if it is missing.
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

# The cluster's pods read secrets through the aks subnet's service endpoint.
key_vault_allowed_subnets = ["aks"]

# Who may write QA's secrets: Entra groups (object IDs), never named people.
key_vault_secrets_officer_group_ids = {
  qa-contributors = "ee3eec5b-3dce-466a-a0e2-055e4cb1d0f0" # SG-McKesson-QA-Contributors
}

container_registry_sku = "Standard"

# Who may push images to QA's registry (e.g. copy them from dev's with az acr import).
container_registry_writer_group_ids = {
  qa-contributors = "ee3eec5b-3dce-466a-a0e2-055e4cb1d0f0" # SG-McKesson-QA-Contributors
}
