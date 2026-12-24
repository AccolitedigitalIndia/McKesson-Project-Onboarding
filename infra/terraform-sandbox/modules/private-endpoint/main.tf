# One private endpoint to one sub-resource of one Azure service, registered in a private DNS zone so the
# service's normal name resolves to the endpoint's private IP inside the VNet.
#
# The endpoint (and its network interface) lives in the resource group of the VNet it is in, not in the
# service's group: that is what lets one shared server (data-nonprod) have an endpoint in every environment.
# Approval is automatic when the service is in the same subscription, as it is here.

resource "azurerm_private_endpoint" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  subnet_id           = var.subnet_id
  tags                = var.tags

  # Same name for the connection and the NIC keeps the portal view readable.
  custom_network_interface_name = "${var.name}-nic"

  private_service_connection {
    name                           = var.name
    private_connection_resource_id = var.target_resource_id
    subresource_names              = [var.subresource]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [var.private_dns_zone_id]
  }
}
