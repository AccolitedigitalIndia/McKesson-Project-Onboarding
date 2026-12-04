variable "name" {
  description = "Cluster name (also its DNS prefix)."
  type        = string
}

variable "identity_name" {
  description = "Name of the cluster's user-assigned identity."
  type        = string
}

variable "data_collection_rule_name" {
  description = "Name of the Container Insights data collection rule."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the cluster. Its nodes go into an AKS-managed MC_ group."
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

variable "tenant_id" {
  description = "Entra tenant for cluster sign-in."
  type        = string
}

variable "subnet_id" {
  description = "Subnet for the nodes (ours, never an AKS-managed VNet)."
  type        = string
}

variable "ingress_public_ip_enabled" {
  description = "Whether a static ingress IP exists (from layers/10-foundation)."
  type        = bool
}

variable "ingress_public_ip_id" {
  description = "Static ingress IP the cluster may attach to its load balancer."
  type        = string
  default     = null
}

variable "container_registry_id" {
  description = "Registry the nodes pull images from."
  type        = string
}

variable "log_analytics_workspace_id" {
  description = "Workspace for Container Insights."
  type        = string
}

variable "kubernetes_version" {
  description = "Kubernetes version (e.g. \"1.36\"), or null for AKS's default."
  type        = string
  default     = null
}

variable "sku_tier" {
  description = "Free, Standard (uptime SLA) or Premium."
  type        = string
  default     = "Free"
}

variable "automatic_upgrade_channel" {
  description = "patch, stable, rapid or node-image, or null for none."
  type        = string
  default     = null
}

variable "node_os_upgrade_channel" {
  description = "None, Unmanaged, SecurityPatch or NodeImage."
  type        = string
  default     = "NodeImage"
}

variable "system_pool" {
  description = "System node pool (autoscaled)."
  type = object({
    vm_size         = string
    min_count       = number
    max_count       = number
    os_disk_size_gb = optional(number, 128)
    max_pods        = optional(number, 110)
  })
}

variable "user_pool" {
  description = "User node pool for the apps (autoscaled), or null for none."
  type = object({
    vm_size         = string
    min_count       = number
    max_count       = number
    os_disk_size_gb = optional(number, 128)
    max_pods        = optional(number, 110)
  })
  default = null
}

variable "pod_cidr" {
  description = "Overlay range for pods. Must not overlap the VNet or anything it connects to."
  type        = string
  default     = "10.244.0.0/16"
}

variable "service_cidr" {
  description = "Range for Kubernetes services. Must not overlap the VNet. Fixed at creation."
  type        = string
  default     = "10.0.0.0/16"
}

variable "dns_service_ip" {
  description = "Cluster DNS address, inside service_cidr. Fixed at creation."
  type        = string
  default     = "10.0.0.10"
}

variable "key_vault_secret_rotation_enabled" {
  description = "Let the CSI driver pick up changed secrets without a pod restart."
  type        = bool
  default     = false
}

variable "cluster_access" {
  description = "Entra groups that may use the cluster, by label: { principal_id = group object ID, role = an \"Azure Kubernetes Service RBAC ...\" role }."
  type = map(object({
    principal_id = string
    role         = string
  }))
}
