# conventions

Names and tags for every resource. It creates nothing. Every layer calls it first and uses its outputs, so
names and tags follow one rule everywhere.

| Output                 | Example (qa)                                                       |
| ---------------------- | ------------------------------------------------------------------ |
| `names`                | `names.key_vault` = `kv-mckesson-onb-qa`, `names.kubernetes_cluster` = `aks-mckesson-onboarding-qa` |
| `tags`                 | the environment's tags + `ManagedBy = terraform` + `Repo`          |
| `prefix`               | `mckesson-onboarding-qa`                                           |
| `subnet_name_format`   | `format(..., "aks")` = `snet-aks-qa`                               |
| `nsg_name_format`      | `format(..., "aks")` = `nsg-aks-qa`                                |
| `identity_name_format` | `format(..., "bff-customer")` = `id-bff-customer-qa`               |

`name_overrides` keeps the exact name of a resource that already exists with a different one (dev's Key Vault
`kv-mckesson-dev01`, registry `acrmckessononboarardingdev`, storage `stmckessondev01`). Unknown keys and names
that break Azure's length or character rules fail the plan.

To name a new kind of resource, add it to `default_names` in `main.tf`.
