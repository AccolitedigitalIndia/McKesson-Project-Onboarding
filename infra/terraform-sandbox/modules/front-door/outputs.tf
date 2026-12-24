output "profile_guid" {
  description = "The profile's unique ID. Origins check it in the X-Azure-FDID header so that only this Front Door can use them."
  value       = azurerm_cdn_frontdoor_profile.this.resource_guid
}

output "endpoint_host_names" {
  description = "Front Door's own host name per site (the CNAME target for the site's public name)."
  value       = { for k, e in azurerm_cdn_frontdoor_endpoint.this : k => e.host_name }
}

output "site_urls" {
  description = "The address each site is served on: its host name, or its endpoint's azurefd.net name when it has none."
  value = {
    for k, s in var.sites : k => "https://${coalesce(s.hostname, azurerm_cdn_frontdoor_endpoint.this[k].host_name)}"
  }
}

output "endpoint_urls" {
  description = "Each site's azurefd.net address. It always works, with Microsoft's certificate, even before the custom host name's DNS exists."
  value       = { for k, e in azurerm_cdn_frontdoor_endpoint.this : k => "https://${e.host_name}" }
}

output "dns_records" {
  description = "The DNS records the domain's owner must create, per site that has a hostname: a TXT record that proves ownership and a CNAME that sends traffic here."
  value = {
    for k, d in azurerm_cdn_frontdoor_custom_domain.this : k => {
      hostname   = d.host_name
      txt_name   = "_dnsauth.${d.host_name}"
      txt_value  = d.validation_token
      cname_name = d.host_name
      cname_to   = azurerm_cdn_frontdoor_endpoint.this[k].host_name
    }
  }
}
