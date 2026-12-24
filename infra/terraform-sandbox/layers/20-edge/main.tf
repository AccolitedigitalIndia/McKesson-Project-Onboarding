# 20-edge: Azure Front Door for the whole non-prod scope: one profile, one WAF policy, and one endpoint + route +
# custom domain per site (a site = one public host name served by one environment). Scope, not environment: run
# with envs/nonprod.
#
# Off until front_door.enabled is true: the SKU, the sites and the DNS names are decided by the Front Door PoC and
# the team that owns the domain. Turning it on creates the profile and the WAF; each site then needs its two DNS
# records (output dns_records) before its certificate is issued.

module "conventions" {
  source = "../../modules/conventions"

  environment    = var.environment
  tags           = var.tags
  name_overrides = var.name_overrides
}

data "azurerm_resource_group" "this" {
  name = var.resource_group_name
}

data "azurerm_log_analytics_workspace" "shared" {
  name                = var.log_analytics.workspace_name
  resource_group_name = var.log_analytics.resource_group_name
}

locals {
  names = module.conventions.names
  tags  = module.conventions.tags
}

module "front_door" {
  source = "../../modules/front-door"
  count  = var.front_door.enabled ? 1 : 0

  profile_name        = local.names.front_door_profile
  waf_policy_name     = local.names.waf_policy
  resource_group_name = data.azurerm_resource_group.this.name
  tags                = local.tags

  sku_name = var.front_door.sku_name
  waf_mode = var.front_door.waf_mode

  rate_limit_per_minute = var.front_door.rate_limit_per_minute
  sites                 = var.front_door.sites

  diagnostics_enabled        = var.diagnostics_enabled
  log_analytics_workspace_id = data.azurerm_log_analytics_workspace.shared.id
}
