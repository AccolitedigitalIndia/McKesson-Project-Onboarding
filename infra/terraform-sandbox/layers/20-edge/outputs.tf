output "front_door_enabled" {
  description = "Whether the Front Door profile exists."
  value       = var.front_door.enabled
}

output "profile_guid" {
  description = "Front Door's unique ID: origins check it in the X-Azure-FDID header (null when off)."
  value       = var.front_door.enabled ? module.front_door[0].profile_guid : null
}

output "site_urls" {
  description = "Where each site is served: its host name, or its azurefd.net name when it has none. Null when off."
  value       = var.front_door.enabled ? module.front_door[0].site_urls : null
}

output "endpoint_urls" {
  description = "Each site's azurefd.net address: works with Microsoft's certificate before the custom host name's DNS exists. Null when off."
  value       = var.front_door.enabled ? module.front_door[0].endpoint_urls : null
}

output "dns_records" {
  description = "DNS records the domain's owner must create per site (TXT to prove ownership, CNAME to route traffic). Null when off."
  value       = var.front_door.enabled ? module.front_door[0].dns_records : null
}
