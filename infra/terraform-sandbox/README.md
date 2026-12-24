# infra/terraform-sandbox

Terraform for the **sandbox** environment. The same code builds dev and QA later: only the files in `envs/<name>/`
differ. When sandbox is proven, this folder is renamed to `infra/terraform`.

## Resource groups

Created by hand beforehand. Terraform only looks them up.

| Resource group                           | Holds                                                    |
| ---------------------------------------- | -------------------------------------------------------- |
| `rg-mckesson-onboarding-tfstate`         | Terraform state (`stmckonboardtfstate`, one container per environment) |
| `rg-mckesson-onboarding-account-sandbox` | Everything that belongs to the sandbox                   |
| `rg-mckesson-onboarding-data-nonprod`    | One PostgreSQL server shared by all non-prod environments, shared Log Analytics |
| `rg-mckesson-onboarding-edge-nonprod`    | Azure Front Door and WAF for all non-prod environments   |

AKS also creates `rg-mckesson-onboarding-aksnodes-sandbox` (node VMs, load balancer) and manages it itself.

## Sandbox network

VNet `172.27.0.0/16` with these subnets, each with an NSG and an empty route table:

| Subnet                  | Range             | Use                                             |
| ----------------------- | ----------------- | ----------------------------------------------- |
| `snet-aks-frontend`     | `172.27.0.0/23`   | AKS `frontend` node pool                        |
| `snet-aks-backend`      | `172.27.2.0/23`   | AKS `backend` node pool                         |
| `snet-data`             | `172.27.4.0/27`   | Reserved                                        |
| `snet-jump`             | `172.27.4.32/27`  | Optional jump VM (off by default)               |
| `snet-private-endpoints`| `172.27.4.64/26`  | Private endpoints: Key Vault, Storage, PostgreSQL |

AKS reserves `169.254.0.0/16`, `172.30.0.0/16`, `172.31.0.0/16` and `192.0.2.0/24`: a VNet must not use them.

## Layers

Each layer has its own state file. The number groups layers by scope; it is not strictly the apply order.
**Apply order: 10, 30, 40, 50, then 20-edge last.** Front Door's origins are the ingress IP from `40-platform`
(set in `envs/nonprod/edge.tfvars`).

| Layer            | Runs against | Holds                                                                                                |
| ---------------- | ------------ | ---------------------------------------------------------------------------------------------------- |
| `10-shared-data` | `nonprod`    | Shared PostgreSQL server, databases and server parameters, shared Log Analytics                      |
| `20-edge`        | `nonprod`    | Front Door (Standard), WAF policy, one endpoint and custom domain per site                           |
| `30-network`     | environment  | VNet, subnets, NSGs, route tables, private DNS zones                                                  |
| `40-platform`    | environment  | Log Analytics, Key Vault, ACR, storage account, ACS email, ingress IP, private endpoints, network diagnostics, jump host (optional) |
| `50-cluster`     | environment  | AKS (two node pools), workload identities                                                             |

Layers 10 and 20 are shared by all non-prod environments and run against `envs/nonprod`. Layers 30 to 50 run against
an environment (`envs/sandbox`). Number `60` is reserved for `60-services` (Service Bus and other resources the
developers add as the code grows); it is created when the first one is needed.

`10-shared-data` does not depend on `30-network`; apply it first, because the PostgreSQL server is the layer most
likely to fail (size availability). It runs in South India, like QA, because B1ms was not available in Central India
for this subscription.
