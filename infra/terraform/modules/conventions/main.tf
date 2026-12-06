# Naming and tagging rules for every resource. No resources here: only computed values.
#
# Top-level resources:  <abbreviation>-<workload>-<env>[-<purpose>]   e.g. vnet-mckesson-onboarding-qa
# Inside a VNet/scope:  <abbreviation>-<purpose>-<env>                e.g. snet-aks-qa, nsg-aks-qa
# No hyphens allowed:   <abbreviation><workload without hyphens><env> e.g. acrmckessononboardingqa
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
  }

  names = merge(local.default_names, var.name_overrides)

  tags = merge(var.tags, {
    ManagedBy = "terraform"
    Repo      = var.repository
  })
}
