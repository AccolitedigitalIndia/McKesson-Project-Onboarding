# user-service and invitation-service on dev

One-time setup that moves dev to the same shape as QA: every app reads its secrets from Key Vault
`kv-mckesson-dev01` with its own workload identity, and `user-service` and `invitation-service` run
next to the customer app. Dev is not built by Terraform yet, so the Azure steps are done by hand here.
Values: `values/values-customer-okta-dev.yaml`.

Cluster `aks-mckesson-onboarding-dev`, namespace `bounteous-mack-onboard-dev`, resource group
`rg-mckesson-onboarding-account-dev`. The cluster already has workload identity, its OIDC issuer and the
Key Vault CSI driver turned on.

## Who does what

| Step | Needs |
| --- | --- |
| 1. Identities and federated credentials | Contributor on the resource group |
| 2. Key Vault read access for the identities | **An admin**: Owner or User Access Administrator. Contributor and Key Vault Administrator cannot grant roles |
| 3. Secrets into the vault | Key Vault Secrets Officer, and your IP allowed through the vault's firewall |
| 4. Images | AcrPush on `acrmckessononboarardingdev` |
| 5. to 8. Deploy and check | kubectl access to the namespace |

```powershell
$rg = "rg-mckesson-onboarding-account-dev"; $ns = "bounteous-mack-onboard-dev"; $kv = "kv-mckesson-dev01"
$issuer = az aks show -g $rg -n aks-mckesson-onboarding-dev --query oidcIssuerProfile.issuerUrl -o tsv
```

## 1. Identities (one per app)

Each identity trusts one Kubernetes ServiceAccount (the chart names them after the app).

```powershell
foreach ($app in "bff-customer", "user-service", "invitation-service") {
  az identity create -g $rg -n "id-$app-dev" -o none
  az identity federated-credential create -g $rg --identity-name "id-$app-dev" -n aks-dev `
    --issuer $issuer --subject "system:serviceaccount:${ns}:$app" --audiences api://AzureADTokenExchange -o none
  "{0}  clientId={1}  principalId={2}" -f "id-$app-dev", (az identity show -g $rg -n "id-$app-dev" --query clientId -o tsv), (az identity show -g $rg -n "id-$app-dev" --query principalId -o tsv)
}
```

Put the three **client IDs** into the values file in place of the `REPLACE-ME` markers
(`keyVault.workloadIdentityClientId` for bff-customer, `services.<app>.workloadIdentityClientId`). They are
not secret. Send the three **principal IDs** to the admin for step 2.

## 2. Key Vault access (admin)

```powershell
$kvId = az keyvault show -n kv-mckesson-dev01 --query id -o tsv
az role assignment create --assignee-object-id <principalId> --assignee-principal-type ServicePrincipal `
  --role "Key Vault Secrets User" --scope $kvId          # once per identity
```

## 3. Secrets

The vault's firewall only lets listed IPs in. Add yours for the duration, and remove it afterwards:

```powershell
$ip = (Invoke-RestMethod https://api.ipify.org)
az keyvault network-rule add -n $kv --ip-address "$ip/32" -o none
```

Copy the three values the customer app already uses out of its hand-made Secret, without printing them
(a temporary file, deleted at once):

```powershell
function Copy-ToVault($key, $name) {
  $b64 = kubectl -n $ns get secret bff-customer-env -o jsonpath="{.data.$key}"
  $f = New-TemporaryFile
  [IO.File]::WriteAllText($f, [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64)))
  az keyvault secret set --vault-name $kv -n $name --file $f -o none; Remove-Item $f
}
Copy-ToVault DATABASE_URL          dev-database-url
Copy-ToVault JWT_SECRET            dev-jwt-secret
Copy-ToVault SIGNIN_AUDIT_HMAC_KEY dev-signin-audit-hmac-key
```

New random values for the two service-to-service keys:

```powershell
function New-Key { [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)) }
az keyvault secret set --vault-name $kv -n dev-user-service-token --value (New-Key) -o none
az keyvault secret set --vault-name $kv -n dev-invitation-api-key --value (New-Key) -o none
```

The Okta secrets: from the Okta org in `OKTA_ISSUER`. Type them in, never paste them into a chat or a file
in the repo:

| Secret | Value |
| --- | --- |
| `dev-okta-client-secret` | The customer app's client secret |
| `BFF-EXT-OKTA-API-URL` | The org URL, e.g. `https://integrator-5878844.okta.com` |
| `BFF-EXT-OKTA-API-TOKEN` | An Okta API token (Security → API → Tokens) of an admin in that org |

```powershell
$s = Read-Host "dev-okta-client-secret" -MaskInput
az keyvault secret set --vault-name $kv -n dev-okta-client-secret --value $s -o none; Remove-Variable s
```

`BFF-EXT-OKTA-API-URL` and `BFF-EXT-OKTA-API-TOKEN` may already exist: developers running
invitation-service locally read them from this vault. Changing them to another Okta org changes it for
those local runs too.

Then close the firewall again:

```powershell
az keyvault network-rule remove -n $kv --ip-address "$ip/32" -o none
```

## 4. Images

Build from the commit you deploy; the tag is its short SHA. The web image bakes the Okta issuer and client
ID, so build it with the values from the values file.

```powershell
$tag = git rev-parse --short HEAD; $acr = "acrmckessononboarardingdev.azurecr.io"
az acr login -n acrmckessononboarardingdev
docker build -f services/user-service/Dockerfile -t $acr/user-service:$tag .
docker build -f services/invitation-service/Dockerfile -t $acr/invitation-service:$tag .
# plus bff-customer, db-migrate and web-customer (web: --build-arg VITE_OKTA_ISSUER=... VITE_OKTA_CLIENT_ID=...)
docker push $acr/user-service:$tag; docker push $acr/invitation-service:$tag
```

## 5. Deploy

The chart now creates `bff-customer-env` from Key Vault. Remove the hand-made Secret of that name first
(its values are in the vault after step 3), then deploy:

```powershell
kubectl -n $ns delete secret bff-customer-env
helm upgrade --install onboarding infra/devops/charts/onboarding -n $ns `
  -f infra/devops/values/values-customer-okta-dev.yaml --set global.registry=$acr --set global.imageTag=$tag `
  --dry-run=server --hide-secret
```

Check the dry run, then run it again without `--dry-run=server --hide-secret` and with `--atomic --wait`.

## 6. Migrations

Once the bff-customer pod is running (its Key Vault mount recreates `bff-customer-env`), run the
`db-migrate` Job (`infra/devops/jobs/db-migrate.yaml`, see the file for the commands).

## 7. Check

```powershell
kubectl -n $ns get pods
kubectl -n $ns port-forward svc/user-service 8003:8003        # then: curl.exe localhost:8003/ready
kubectl -n $ns port-forward svc/invitation-service 8007:8007  # then: curl.exe localhost:8007/health
```

`invitation-service` answers 503 on `/health` until user-service is ready, and stops at startup if it
cannot read its two Okta secrets (look for that in `kubectl -n $ns logs deploy/invitation-service`).

## What calls these services

- `bff-customer` calls `user-service` for bounced invitation emails (needs an ACS email service, which dev
  does not have yet).
- `bff-customer` calls `invitation-service` when a customer asks for a new invitation (an expired
  activation link). Plain http is allowed only because `ENVIRONMENT=dev`; QA needs an https URL. To call it
  directly, use `port-forward` with the `X-API-Key` header (`dev-invitation-api-key`).
- The staff app (`bff-internal`) does not call `invitation-service` yet, and is not deployed.

## When a pod cannot read the vault

| Symptom | Cause |
| --- | --- |
| Pod stuck in `ContainerCreating`, event `FailedMount` ... `403` | Step 2 not done for that identity, or the role is not active yet (wait a few minutes) |
| `FailedMount` ... `AADSTS70021` / no matching federated identity | Federated credential subject does not match `system:serviceaccount:<namespace>:<app>` |
| `FailedMount` ... `SecretNotFound` | The secret name in the values file is not in the vault (step 3) |
| `secret "bff-customer-env" not found` in the db-migrate Job | Run it after the bff-customer pod is up (step 6) |
