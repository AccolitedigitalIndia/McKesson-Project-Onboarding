# Naming and tagging rules for every resource. No resources here: only computed values.
#
# "environment" is either an environment (sandbox, dev, qa, ...) or a shared scope (nonprod, prod). Resources
# that belong to one environment carry its name; resources shared by several carry the scope's name.
#
# Top-level resources:  <abbreviation>-<workload>-<env>[-<purpose>]   e.g. vnet-mckesson-onboarding-sandbox
# Inside a VNet/scope:  <abbreviation>-<purpose>-<env>                e.g. snet-aks-frontend-sandbox
# No hyphens allowed:   <abbreviation><workload without hyphens><env> e.g. acrmckessononboardingsandbox
locals {
  prefix        = "${var.workload}-${var.environment}"
  compact       = replace(var.workload, "-", "")
  compact_short = replace(var.workload_short, "-", "")

  default_names = {
    virtual_network       = "vnet-${local.prefix}"
    log_analytics         = "law-${local.prefix}"
    action_group          = "ag-${local.prefix}"
    data_collection_rule  = "dcr-${local.prefix}"
    key_vault             = "kv-${var.workload_short}-${var.environment}"
    container_registry    = "acr${local.compact}${var.environment}"
    ingress_public_ip     = "pip-${local.prefix}-ingress"
    postgresql            = "psql-${local.prefix}"
    storage_archive       = "st${local.compact_short}${var.environment}arch"
    communication_service = "acs-${local.prefix}"
    email_service         = "email-${local.prefix}"
    kubernetes_cluster    = "aks-${local.prefix}"

    # Access path for the cloud team (no VPN): a jump VM reached through Azure Bastion.
    bastion        = "bas-${local.prefix}"
    jump_vm        = "vm-jump-${var.environment}"
    jump_nat       = "natgw-${local.prefix}-jump"
    jump_public_ip = "pip-${local.prefix}-jump-nat"

    # Front Door (shared per scope). The WAF policy name allows letters and digits only.
    front_door_profile = "afd-${local.prefix}"
    waf_policy         = "waf${local.compact}${var.environment}"
  }

  names = merge(local.default_names, var.name_overrides)

  tags = merge(var.tags, {
    ManagedBy = "terraform"
    Repo      = var.repository
  })
}
