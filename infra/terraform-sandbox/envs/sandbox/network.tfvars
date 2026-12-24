# 30-network settings for sandbox: the VNet, its subnets, NSGs and route tables.

# Dev uses 172.28.0.0/16 and QA 172.29.0.0/16 (confirmed in Azure). Ranges must not overlap, or later peering or
# VPN access is blocked. Reserved by AKS, never usable: 172.30.0.0/16 and 172.31.0.0/16 (also 169.254.0.0/16, 192.0.2.0/24). Next free: 172.26.0.0/16.
address_space = ["172.27.0.0/16"]

# Subnets are named snet-<key>-sandbox. Every subnet has a network security group and an (empty) route table.
#
# Sizes: AKS uses Azure CNI Overlay, so pods take no VNet addresses and a node needs one: /23 is far more than
# enough and leaves room to scale. The PostgreSQL server uses private endpoints, so snet-data holds nothing today:
# it is reserved for a data-tier resource that needs a subnet of its own.
subnets = {
  aks-frontend = {
    address_prefixes = ["172.27.0.0/23"]
    route_table      = true
    security_rules = [
      # Open to the internet until Front Door fronts this environment; then change the source to the
      # AzureFrontDoor.Backend service tag so that only Front Door can reach the ingress.
      {
        name                    = "allow-ingress-http-https"
        priority                = 100
        direction               = "Inbound"
        access                  = "Allow"
        protocol                = "Tcp"
        source_address_prefix   = "Internet"
        destination_port_ranges = ["80", "443"]
        description             = "Internet to the ingress of the internet-facing pods"
      },
    ]
  }

  aks-backend = {
    address_prefixes = ["172.27.2.0/23"]
    route_table      = true
    security_rules = [
      # Azure's default rules already deny the internet; this makes it explicit and survives a careless allow rule.
      {
        name                    = "deny-internet-inbound"
        priority                = 4000
        direction               = "Inbound"
        access                  = "Deny"
        protocol                = "*"
        source_address_prefix   = "Internet"
        destination_port_ranges = ["*"]
        description             = "Internal-only pods are never reachable from the internet"
      },
    ]
  }

  data = {
    address_prefixes                = ["172.27.4.0/27"]
    route_table                     = true
    default_outbound_access_enabled = false
    security_rules = [
      {
        name                    = "allow-postgres-from-backend-and-jump"
        priority                = 100
        direction               = "Inbound"
        access                  = "Allow"
        protocol                = "Tcp"
        source_address_prefixes = ["172.27.2.0/23", "172.27.4.32/27"]
        destination_port_ranges = ["5432"]
        description             = "Backend pods and the jump host to PostgreSQL"
      },
      {
        name                    = "deny-vnet-inbound"
        priority                = 4000
        direction               = "Inbound"
        access                  = "Deny"
        protocol                = "*"
        source_address_prefix   = "VirtualNetwork"
        destination_port_ranges = ["*"]
        description             = "Nothing else in the VNet reaches the data subnet"
      },
    ]
  }

  jump = {
    address_prefixes                = ["172.27.4.32/27"]
    route_table                     = true
    default_outbound_access_enabled = false # outbound goes through the NAT gateway (jump_host in platform.tfvars)
    security_rules = [
      # Bastion reaches the VM from inside the VNet (Azure's default rules allow that). Nothing from outside.
      {
        name                    = "deny-internet-inbound"
        priority                = 4000
        direction               = "Inbound"
        access                  = "Deny"
        protocol                = "*"
        source_address_prefix   = "Internet"
        destination_port_ranges = ["*"]
        description             = "The jump host has no public IP; nothing from the internet"
      },
    ]
  }

  private-endpoints = {
    address_prefixes                  = ["172.27.4.64/26"]
    route_table                       = true
    default_outbound_access_enabled   = false
    private_endpoint_network_policies = "Enabled" # so that the rules below apply to the endpoints
    security_rules = [
      {
        name                    = "allow-https-from-workloads"
        priority                = 100
        direction               = "Inbound"
        access                  = "Allow"
        protocol                = "Tcp"
        source_address_prefixes = ["172.27.0.0/23", "172.27.2.0/23", "172.27.4.32/27"]
        destination_port_ranges = ["443"]
        description             = "Key Vault and Storage, from both node pools and the jump host"
      },
      {
        # The point of the frontend/backend split: internet-facing pods cannot reach the database.
        name                    = "allow-postgres-from-backend-and-jump"
        priority                = 110
        direction               = "Inbound"
        access                  = "Allow"
        protocol                = "Tcp"
        source_address_prefixes = ["172.27.2.0/23", "172.27.4.32/27"]
        destination_port_ranges = ["5432"]
        description             = "PostgreSQL, from the backend pool and the jump host only"
      },
      {
        name                    = "deny-other-vnet-inbound"
        priority                = 4000
        direction               = "Inbound"
        access                  = "Deny"
        protocol                = "*"
        source_address_prefix   = "VirtualNetwork"
        destination_port_ranges = ["*"]
        description             = "Everything else in the VNet is refused"
      },
    ]
  }
}
