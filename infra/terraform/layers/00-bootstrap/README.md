# 00-bootstrap

What has to exist before any layer can run, created once by hand with the Azure CLI. There is no Terraform
here: it would need somewhere to keep its own state.

## 1. Resource group

Terraform never creates or deletes resource groups. `rg-mckesson-onboarding-account-qa` exists. Whoever runs
Terraform needs **Owner** on it.

For now the state account also sits in QA's group (`envs/qa/backend.hcl`). It moves to its own group
`rg-mckesson-onboarding-tfstate` later (below).

## 2. State storage (Git Bash, from the repo root, Owner on QA's group)

```bash
export MSYS_NO_PATHCONV=1        # stops Git Bash rewriting /subscriptions/... paths
RG=rg-mckesson-onboarding-account-qa   # for now; see "Moving the state account"
SA=stmckonboardtfstate                 # must match envs/qa/backend.hcl

az storage account check-name -n $SA      # "nameAvailable": true? If not, pick another and change backend.hcl

az storage account create -g $RG -n $SA -l centralindia \
  --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 \
  --allow-blob-public-access false --allow-shared-key-access false

# Recover an overwritten or deleted state file.
az storage account blob-service-properties update -g $RG --account-name $SA \
  --enable-versioning true \
  --enable-delete-retention true --delete-retention-days 30 \
  --enable-container-delete-retention true --container-delete-retention-days 30

# Entra ID access only (no keys): you need a data role to read and write state.
SA_ID=$(az storage account show -g $RG -n $SA --query id -o tsv)
az role assignment create --role "Storage Blob Data Contributor" --scope "$SA_ID" \
  --assignee-object-id "$(az ad signed-in-user show --query id -o tsv)" --assignee-principal-type User

# Wait a few minutes for the role to apply, then:
az storage container create --account-name $SA -n tfstate-qa --auth-mode login   # 3-63 characters

# Nobody deletes the state account by accident.
az lock create -n no-delete --lock-type CanNotDelete -g $RG \
  --resource-name $SA --resource-type Microsoft.Storage/storageAccounts
```

The account-level role above is for whoever creates containers. Anyone else who runs Terraform needs
`Storage Blob Data Contributor` on **their environment's container only**
(`--scope "$SA_ID/blobServices/default/containers/tfstate-qa"`), not on the account: state can hold secrets, and
one account holds both environments' state. Better: give it to the team's Entra group instead of to each person.

## Moving the state account (later)

Once `rg-mckesson-onboarding-tfstate` exists. The account keeps its name and address; only its group changes.

1. Nobody runs Terraform during the move.
2. `az lock delete -n no-delete -g rg-mckesson-onboarding-account-qa --resource-name stmckonboardtfstate --resource-type Microsoft.Storage/storageAccounts`
3. `az resource move --destination-group rg-mckesson-onboarding-tfstate --ids "$SA_ID"`
4. Put the lock back on it in the new group (the `az lock create` above, with the new group).
5. Set `resource_group_name = "rg-mckesson-onboarding-tfstate"` in `envs/qa/backend.hcl` **and**
   `envs/dev/backend.hcl` (both point at the same account). The next run's `init -reconfigure` picks it up; the
   state itself does not change.

Role assignments made directly on the account do **not** move with it: re-create them afterwards (the
`az role assignment create` above, with the new `SA_ID`).

Until then the delete lock on the account also stops anyone deleting QA's resource group by accident, which would
take the state with it. Terraform never touches the state account: it is not in any layer.

## Later

- A container per new environment. **Dev's first `init` fails until `tfstate-dev` exists**; create it the same
  way as `tfstate-qa` (same account, same `Storage Blob Data Contributor` role for whoever runs dev):
  ```bash
  az storage container create --account-name stmckonboardtfstate -n tfstate-dev --auth-mode login
  ```
- For pull-request plans in CI: a read-only identity with GitHub OIDC trust
  (`repo:AccolitedigitalIndia@135004120/McKesson-Project-Onboarding@1463765083:pull_request`: the repository uses
  immutable subjects, see `modules/github-deploy-identity/README.md`), Reader on the environment's resource
  group and `Storage Blob Data Reader` on the state account. See the README, "CI".
