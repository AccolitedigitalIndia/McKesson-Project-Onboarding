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

variable "api_server_authorized_ip_ranges" {
  description = "Public IP ranges (CIDR) allowed to reach the Kubernetes API server. Empty = any address (Entra ID RBAC still applies). Include the CI runners and the jump host's outbound IP before setting this."
  type        = list(string)
  default     = []
}

variable "ingress_public_ip_enabled" {
  description = "Whether a static ingress IP exists (from layers/40-platform)."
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

variable "node_resource_group_name" {
  description = "Name of the node resource group AKS creates, or null for AKS's default (MC_<rg>_<cluster>_<region>, which is refused above 80 characters)."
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

variable "diagnostics_enabled" {
  description = "Send the Kubernetes audit log (kube-audit-admin) to Log Analytics."
  type        = bool
  default     = true
}

variable "node_os_upgrade_channel" {
  description = "None, Unmanaged, SecurityPatch or NodeImage."
  type        = string
  default     = "NodeImage"
}

variable "system_pool" {
  description = "System node pool (autoscaled). It also runs the apps placed on it by label, here the internet-facing ones."
  type = object({
    name            = optional(string, "frontend")
    subnet_id       = string
    vm_size         = string
    min_count       = number
    max_count       = number
    os_disk_size_gb = optional(number, 128)
    max_pods        = optional(number, 110)
    zones           = optional(list(string))
    labels          = optional(map(string), {})
  })
}

variable "user_pools" {
  description = "Extra node pools by key (autoscaled), each in its own subnet. Labels let pods choose a pool; taints keep other pods off it (and need matching tolerations in the Helm charts)."
  type = map(object({
    name            = string
    subnet_id       = string
    vm_size         = string
    min_count       = number
    max_count       = number
    os_disk_size_gb = optional(number, 128)
    max_pods        = optional(number, 110)
    zones           = optional(list(string))
    labels          = optional(map(string), {})
    taints          = optional(list(string), [])
  }))
  default = {}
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


variable "azure_policy_enabled" {
  description = "Azure Policy add-on (Gatekeeper). Reports or blocks pods against the policies assigned to the cluster."
  type        = bool
  default     = false
}

variable "image_cleaner_enabled" {
  description = "Image Cleaner (Eraser): removes unused, vulnerable images from the nodes."
  type        = bool
  default     = false
}

variable "image_cleaner_interval_hours" {
  description = "How often Image Cleaner runs, in hours (24 to 2160)."
  type        = number
  default     = 168
}

variable "default_nginx_controller" {
  description = "Web App Routing's default nginx controller: AnnotationControlled (AKS's default: a public controller on an auto-assigned IP), External, Internal or None (no default controller)."
  type        = string
  default     = "AnnotationControlled"

  validation {
    condition     = contains(["AnnotationControlled", "External", "Internal", "None"], var.default_nginx_controller)
    error_message = "default_nginx_controller must be AnnotationControlled, External, Internal or None."
  }
}
