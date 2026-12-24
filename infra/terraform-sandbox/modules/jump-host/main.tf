# The cloud team's way in when there is no VPN: a small Linux VM inside the VNet with NO public IP, reached
# through Azure Bastion from the portal. From the VM, `psql`, `kubectl`/`az aks` and `az keyvault` reach the
# private endpoints and private DNS names exactly as the apps do.
#
# Why a NAT gateway: a new subnet has no default outbound internet access, so a VM with no public IP could not
# install packages or reach Azure's APIs. The NAT gateway gives the jump subnet outbound-only access (nothing can
# connect in) and one fixed outbound IP. That IP is also the one to allow on the Kubernetes API server and any
# firewall that has to admit the team.
#
# Bastion SKU: "Developer" is free and needs no subnet, but connects to one VM at a time through the portal and
# does not support native-client tunnelling. "Basic"/"Standard" need an AzureBastionSubnet (/26) and a public IP
# and cost a fixed monthly amount. Developer is not offered in every region: if the plan or apply says so,
# switch the SKU in the environment's platform.tfvars.

resource "azurerm_network_interface" "this" {
  name                = "${var.vm_name}-nic"
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags

  ip_configuration {
    name                          = "internal"
    subnet_id                     = var.subnet_id
    private_ip_address_allocation = "Dynamic"
  }
}

resource "azurerm_linux_virtual_machine" "this" {
  name                = var.vm_name
  resource_group_name = var.resource_group_name
  location            = var.location
  size                = var.vm_size
  tags                = var.tags

  admin_username                  = var.admin_username
  disable_password_authentication = true
  network_interface_ids           = [azurerm_network_interface.this.id]
  secure_boot_enabled             = true
  vtpm_enabled                    = true

  # The public half of the key. The private half is kept by the team (never in Terraform or its state).
  admin_ssh_key {
    username   = var.admin_username
    public_key = var.admin_public_key
  }

  # Entra sign-in for SSH (the AADSSHLoginForLinux extension below) needs an identity on the VM.
  identity {
    type = "SystemAssigned"
  }

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "StandardSSD_LRS"
    disk_size_gb         = 64
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "0001-com-ubuntu-server-jammy"
    sku       = "22_04-lts-gen2"
    version   = "latest"
  }

  # Client tools. Runs once at first boot; logs in /var/log/cloud-init-output.log.
  custom_data = base64encode(<<-EOT
    #cloud-config
    package_update: true
    packages:
      - postgresql-client
      - jq
      - curl
      - ca-certificates
      - apt-transport-https
    runcmd:
      - curl -sL https://aka.ms/InstallAzureCLIDeb | bash
      - az aks install-cli
  EOT
  )

  lifecycle {
    # custom_data only matters at first boot; changing it must not rebuild a VM people have configured.
    ignore_changes = [custom_data]
  }

  depends_on = [azurerm_subnet_nat_gateway_association.this]
}

# People sign in with their Entra ID (az ssh vm, or Bastion with Entra authentication) instead of shared keys.
resource "azurerm_virtual_machine_extension" "aad_ssh" {
  name                       = "AADSSHLoginForLinux"
  virtual_machine_id         = azurerm_linux_virtual_machine.this.id
  publisher                  = "Microsoft.Azure.ActiveDirectory"
  type                       = "AADSSHLoginForLinux"
  type_handler_version       = "1.0"
  auto_upgrade_minor_version = true
}

# Outbound-only internet access for the jump subnet.
resource "azurerm_public_ip" "nat" {
  count = var.nat_gateway_enabled ? 1 : 0

  name                = var.nat_public_ip_name
  resource_group_name = var.resource_group_name
  location            = var.location
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = var.tags
}

resource "azurerm_nat_gateway" "this" {
  count = var.nat_gateway_enabled ? 1 : 0

  name                    = var.nat_gateway_name
  resource_group_name     = var.resource_group_name
  location                = var.location
  sku_name                = "Standard"
  idle_timeout_in_minutes = 4
  tags                    = var.tags
}

resource "azurerm_nat_gateway_public_ip_association" "this" {
  count = var.nat_gateway_enabled ? 1 : 0

  nat_gateway_id       = azurerm_nat_gateway.this[0].id
  public_ip_address_id = azurerm_public_ip.nat[0].id
}

resource "azurerm_subnet_nat_gateway_association" "this" {
  count = var.nat_gateway_enabled ? 1 : 0

  subnet_id      = var.subnet_id
  nat_gateway_id = azurerm_nat_gateway.this[0].id
}

# Bastion. Developer needs only the VNet; Basic and Standard also need the AzureBastionSubnet and a public IP.
resource "azurerm_public_ip" "bastion" {
  count = var.bastion_sku == "Developer" ? 0 : 1

  name                = "${var.bastion_name}-pip"
  resource_group_name = var.resource_group_name
  location            = var.location
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = var.tags
}

resource "azurerm_bastion_host" "this" {
  name                = var.bastion_name
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = var.bastion_sku
  tags                = var.tags

  virtual_network_id = var.bastion_sku == "Developer" ? var.virtual_network_id : null

  dynamic "ip_configuration" {
    for_each = var.bastion_sku == "Developer" ? [] : [1]
    content {
      name                 = "configuration"
      subnet_id            = var.bastion_subnet_id
      public_ip_address_id = azurerm_public_ip.bastion[0].id
    }
  }

  lifecycle {
    precondition {
      condition     = var.bastion_sku == "Developer" || var.bastion_subnet_id != null
      error_message = "Bastion SKU ${var.bastion_sku} needs bastion_subnet_id (an AzureBastionSubnet of at least /26)."
    }
  }
}
