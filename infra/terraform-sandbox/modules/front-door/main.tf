# Azure Front Door: one profile for a scope (all of non-prod), with one endpoint, origin group, origin and route per
# site (a site = one host name served by one environment's ingress), and a custom domain per site that has a
# hostname, all behind one WAF policy.
#
# A site with hostname = null has no custom domain: it is served on its endpoint's own name (<endpoint>-<hash>.
# z01.azurefd.net) with Microsoft's certificate, so it needs no DNS records and no help from the domain's owner.
# Use it to try Front Door before the host names are agreed. It needs origin_host_header (see variables).
#
# TLS: Front Door issues and renews a free managed certificate for each custom domain. The domain's owner (the IT
# team that manages DNS) must create two records per site, listed in the `dns_records` output:
#   TXT    _dnsauth.<host>   = validation token   (proves ownership; needed until the certificate is issued)
#   CNAME  <host>            = the endpoint's host name (sends traffic through Front Door)
# This replaces a Let's Encrypt certificate on the ingress for the public side. The ingress still needs a valid
# certificate for the host name Front Door sends to it (origin_host_header) when forwarding over HTTPS.
#
# Origins: a public origin (the ingress's public IP or name) works on any SKU; lock it down so only Front Door can
# reach it (the AzureFrontDoor.Backend service tag in the NSG, and a check of the X-Azure-FDID header against the
# `profile_guid` output). Private Link origins (no public IP on the ingress at all) need the Premium SKU.

locals {
  # Sites with a custom domain of their own (the others use the endpoint's azurefd.net name).
  custom_domain_sites = { for k, s in var.sites : k => s if s.hostname != null }
}

resource "azurerm_cdn_frontdoor_profile" "this" {
  name                     = var.profile_name
  resource_group_name      = var.resource_group_name
  sku_name                 = var.sku_name
  response_timeout_seconds = 60
  tags                     = var.tags
}

# WAF. Detection logs what it would block; Prevention blocks. Microsoft's managed rule sets need Premium.
resource "azurerm_cdn_frontdoor_firewall_policy" "this" {
  name                = var.waf_policy_name
  resource_group_name = var.resource_group_name
  sku_name            = azurerm_cdn_frontdoor_profile.this.sku_name
  enabled             = true
  mode                = var.waf_mode
  tags                = var.tags

  # Rate limit per client IP: more than rate_limit_per_minute requests in a minute from one address is blocked
  # (logged only while mode is Detection). Works on Standard. Null = no rule.
  dynamic "custom_rule" {
    for_each = var.rate_limit_per_minute == null ? [] : [var.rate_limit_per_minute]
    content {
      name                           = "RateLimitPerClientIp"
      type                           = "RateLimitRule"
      action                         = "Block"
      enabled                        = true
      priority                       = 100
      rate_limit_duration_in_minutes = 1
      rate_limit_threshold           = custom_rule.value

      # Every address: the limit applies to all traffic, counted per client IP.
      match_condition {
        match_variable = "RemoteAddr"
        operator       = "IPMatch"
        match_values   = ["0.0.0.0/0", "::/0"]
      }
    }
  }

  dynamic "managed_rule" {
    for_each = var.sku_name == "Premium_AzureFrontDoor" ? {
      "Microsoft_DefaultRuleSet"    = "2.1"
      "Microsoft_BotManagerRuleSet" = "1.1"
    } : {}
    content {
      type    = managed_rule.key
      version = managed_rule.value
      action  = managed_rule.key == "Microsoft_DefaultRuleSet" ? "Block" : "Log"
    }
  }
}

resource "azurerm_cdn_frontdoor_endpoint" "this" {
  for_each = var.sites

  name                     = "ep-${each.key}"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this.id
  tags                     = var.tags
}

resource "azurerm_cdn_frontdoor_origin_group" "this" {
  for_each = var.sites

  name                     = "og-${each.key}"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this.id

  session_affinity_enabled = false

  load_balancing {
    sample_size                 = 4
    successful_samples_required = 3
  }

  health_probe {
    path                = each.value.health_probe_path
    protocol            = "Https"
    request_type        = "HEAD"
    interval_in_seconds = 100
  }
}

resource "azurerm_cdn_frontdoor_origin" "this" {
  for_each = var.sites

  name                          = "origin-${each.key}"
  cdn_frontdoor_origin_group_id = azurerm_cdn_frontdoor_origin_group.this[each.key].id
  enabled                       = true

  host_name          = each.value.origin_host_name
  origin_host_header = coalesce(each.value.origin_host_header, each.value.hostname)
  http_port          = 80
  https_port         = 443
  priority           = 1
  weight             = 1000

  # Never forward to an origin whose certificate does not match the name.
  certificate_name_check_enabled = true

  dynamic "private_link" {
    for_each = each.value.private_link == null ? [] : [each.value.private_link]
    content {
      location               = private_link.value.location
      private_link_target_id = private_link.value.target_id
      request_message        = private_link.value.request_message
      target_type            = private_link.value.target_type
    }
  }
}

resource "azurerm_cdn_frontdoor_custom_domain" "this" {
  for_each = local.custom_domain_sites

  name                     = replace(each.value.hostname, ".", "-")
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this.id
  host_name                = each.value.hostname

  tls {
    certificate_type = "ManagedCertificate"
    minimum_version  = "TLS12"
  }
}

resource "azurerm_cdn_frontdoor_route" "this" {
  for_each = var.sites

  name                          = "route-${each.key}"
  cdn_frontdoor_endpoint_id     = azurerm_cdn_frontdoor_endpoint.this[each.key].id
  cdn_frontdoor_origin_group_id = azurerm_cdn_frontdoor_origin_group.this[each.key].id
  cdn_frontdoor_origin_ids      = [azurerm_cdn_frontdoor_origin.this[each.key].id]

  cdn_frontdoor_custom_domain_ids = each.value.hostname == null ? [] : [azurerm_cdn_frontdoor_custom_domain.this[each.key].id]
  # Always on, so a site with a custom domain can also be tested on its endpoint's azurefd.net name before its DNS
  # records exist. (The WAF policy covers the endpoint as well as the custom domain.)
  link_to_default_domain = true

  supported_protocols    = ["Http", "Https"]
  patterns_to_match      = ["/*"]
  forwarding_protocol    = "HttpsOnly"
  https_redirect_enabled = true
}

resource "azurerm_cdn_frontdoor_custom_domain_association" "this" {
  for_each = local.custom_domain_sites

  cdn_frontdoor_custom_domain_id = azurerm_cdn_frontdoor_custom_domain.this[each.key].id
  cdn_frontdoor_route_ids        = [azurerm_cdn_frontdoor_route.this[each.key].id]
}

# Attach the WAF policy to every site's domain and endpoint.
resource "azurerm_cdn_frontdoor_security_policy" "this" {
  count = length(var.sites) == 0 ? 0 : 1

  name                     = "waf-for-all-sites"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this.id

  security_policies {
    firewall {
      cdn_frontdoor_firewall_policy_id = azurerm_cdn_frontdoor_firewall_policy.this.id

      association {
        patterns_to_match = ["/*"]

        dynamic "domain" {
          for_each = azurerm_cdn_frontdoor_custom_domain.this
          content {
            cdn_frontdoor_domain_id = domain.value.id
          }
        }

        dynamic "domain" {
          for_each = azurerm_cdn_frontdoor_endpoint.this
          content {
            cdn_frontdoor_domain_id = domain.value.id
          }
        }
      }
    }
  }
}

resource "azurerm_monitor_diagnostic_setting" "this" {
  count = var.diagnostics_enabled ? 1 : 0

  name                       = "to-log-analytics"
  target_resource_id         = azurerm_cdn_frontdoor_profile.this.id
  log_analytics_workspace_id = var.log_analytics_workspace_id

  enabled_log {
    category_group = "allLogs"
  }
}
