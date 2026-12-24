variable "vm_name" {
  description = "Jump VM name."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the VM, NAT gateway and Bastion."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "tags" {
  description = "Tags for every resource this module creates."
  type        = map(string)
}

variable "subnet_id" {
  description = "The jump subnet. It has no public IP and (with nat_gateway_enabled) outbound-only internet access."
  type        = string
}

variable "virtual_network_id" {
  description = "The VNet Bastion attaches to (Developer SKU)."
  type        = string
}

variable "vm_size" {
  description = "VM size. A small burstable size is enough for psql and kubectl."
  type        = string
  default     = "Standard_B2s"
}

variable "admin_username" {
  description = "Local admin user (used by the SSH key; people normally sign in with Entra ID)."
  type        = string
  default     = "azureadmin"
}

variable "admin_public_key" {
  description = "SSH public key for the local admin (ssh-keygen -t ed25519). The private key stays with the team, never in the repo."
  type        = string
}

variable "nat_gateway_enabled" {
  description = "NAT gateway for outbound-only internet access from the jump subnet. Off only if something else gives the subnet outbound access."
  type        = bool
  default     = true
}

variable "nat_gateway_name" {
  description = "NAT gateway name."
  type        = string
}

variable "nat_public_ip_name" {
  description = "Name of the NAT gateway's public IP."
  type        = string
}

variable "bastion_name" {
  description = "Bastion host name."
  type        = string
}

variable "bastion_sku" {
  description = "Developer (free, no subnet, one VM at a time through the portal), Basic or Standard (fixed monthly cost, need an AzureBastionSubnet)."
  type        = string
  default     = "Developer"

  validation {
    condition     = contains(["Developer", "Basic", "Standard"], var.bastion_sku)
    error_message = "bastion_sku must be Developer, Basic or Standard."
  }
}

variable "bastion_subnet_id" {
  description = "The AzureBastionSubnet (at least /26). Needed for Basic and Standard, not for Developer."
  type        = string
  default     = null
}
