variable "name" {
  description = "Endpoint name (pep-<service>-<workload>-<env>)."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group of the VNet the endpoint goes into."
  type        = string
}

variable "location" {
  description = "Azure region of the VNet (the endpoint must be in the VNet's region)."
  type        = string
}

variable "tags" {
  description = "Tags for the endpoint."
  type        = map(string)
}

variable "subnet_id" {
  description = "The private-endpoints subnet."
  type        = string
}

variable "target_resource_id" {
  description = "The service the endpoint connects to (server, vault, storage account, registry)."
  type        = string
}

variable "subresource" {
  description = "The service's sub-resource: postgresqlServer, vault, blob, registry, ..."
  type        = string
}

variable "private_dns_zone_id" {
  description = "Private DNS zone (privatelink.<service>...) linked to the VNet."
  type        = string
}
