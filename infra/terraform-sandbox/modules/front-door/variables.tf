variable "profile_name" {
  description = "Front Door profile name."
  type        = string
}

variable "waf_policy_name" {
  description = "WAF policy name (letters and digits only)."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the profile (the edge group)."
  type        = string
}

variable "tags" {
  description = "Tags for every resource this module creates."
  type        = map(string)
}

variable "sku_name" {
  description = "Standard_AzureFrontDoor (public origins; WAF custom rules only) or Premium_AzureFrontDoor (adds Private Link origins and the managed WAF rule sets)."
  type        = string

  validation {
    condition     = contains(["Standard_AzureFrontDoor", "Premium_AzureFrontDoor"], var.sku_name)
    error_message = "sku_name must be Standard_AzureFrontDoor or Premium_AzureFrontDoor."
  }
}

variable "waf_mode" {
  description = "Detection (log only) or Prevention (block). Start with Detection, read the logs, then switch."
  type        = string
  default     = "Detection"

  validation {
    condition     = contains(["Detection", "Prevention"], var.waf_mode)
    error_message = "waf_mode must be Detection or Prevention."
  }
}

variable "rate_limit_per_minute" {
  description = "WAF rate limit: requests per minute from one client IP before it is blocked (logged in Detection). Null = no limit."
  type        = number
  default     = null

  validation {
    condition     = var.rate_limit_per_minute == null ? true : var.rate_limit_per_minute >= 10
    error_message = "rate_limit_per_minute must be at least 10 (Front Door's minimum), or null."
  }
}

variable "sites" {
  description = <<-EOT
    The sites Front Door serves, by key (e.g. sandbox-web). Each:
      hostname            the public host name (the IT team creates its DNS records), or null for no custom
                          domain: the site is then served on its endpoint's own azurefd.net name, with no DNS records
      origin_host_name    where Front Door forwards to: the ingress's public IP or its DNS name
      origin_host_header  Host header sent to the origin; default = hostname. It must match the ingress's certificate.
                          Required when hostname is null.
      health_probe_path   path probed over HTTPS (HEAD)
      private_link        null for a public origin (any SKU), or { target_id, location, request_message, target_type }
                          for a Private Link origin (Premium only; the connection must then be approved on the target)
  EOT
  type = map(object({
    hostname           = optional(string)
    origin_host_name   = string
    origin_host_header = optional(string)
    health_probe_path  = optional(string, "/")
    private_link = optional(object({
      target_id       = string
      location        = string
      request_message = optional(string, "Front Door")
      target_type     = optional(string)
    }))
  }))
  default = {}

  validation {
    condition     = alltrue([for s in values(var.sites) : s.hostname != null || s.origin_host_header != null])
    error_message = "A site without a hostname (served on Front Door's own name) needs origin_host_header: the name the ingress's certificate is for."
  }

  validation {
    condition     = var.sku_name == "Premium_AzureFrontDoor" || alltrue([for s in values(var.sites) : s.private_link == null])
    error_message = "Private Link origins need the Premium SKU (sku_name = Premium_AzureFrontDoor)."
  }
}

variable "diagnostics_enabled" {
  description = "Send Front Door and WAF logs to Log Analytics."
  type        = bool
  default     = true
}

variable "log_analytics_workspace_id" {
  description = "Log Analytics workspace for diagnostics."
  type        = string
  default     = null
}
