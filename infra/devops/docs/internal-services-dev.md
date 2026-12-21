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

Copy the values the customer app already uses out of its hand-made Secret, without printing them
(a temporary file, deleted at once). Skip `OKTA_EVENT_HOOK_SECRET` if that Secret does not have it, and type
the Okta event hook's "Authentication secret" in instead, as for the Okta secrets below:

```powershell
function Copy-ToVault($key, $name) {
  $b64 = kubectl -n $ns get secret bff-customer-env -o jsonpath="{.data.$key}"
  $f = New-TemporaryFile
  [IO.File]::WriteAllText($f, [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64)))
  az keyvault secret set --vault-name $kv -n $name --file $f -o none; Remove-Item $f
}
Copy-ToVault DATABASE_URL           dev-database-url
Copy-ToVault SIGNIN_AUDIT_HMAC_KEY  dev-signin-audit-hmac-key
Copy-ToVault OKTA_EVENT_HOOK_SECRET dev-okta-event-hook-secret
```

NOTE: this snippet is the first-time setup. The live secret now also holds a `bff-internal` entry (see `docs/handover-staff-role-admin.md`); re-running it as it stands would drop that entry, so read the current JSON and add to it instead.

New random values for the service-to-service keys. user-service gives each caller its own key: bff-customer
sends `dev-user-service-token`, invitation-service sends `dev-invitation-user-service-token`, and
user-service reads both from the JSON in `dev-user-service-tokens`. All three are written together; JSON goes
through a file because `az` on Windows mangles quotes in `--value`.

```powershell
function New-Key { [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)) }
$bffKey = New-Key; $invKey = New-Key
az keyvault secret set --vault-name $kv -n dev-user-service-token --value $bffKey -o none
az keyvault secret set --vault-name $kv -n dev-invitation-user-service-token --value $invKey -o none
$f = New-TemporaryFile
[IO.File]::WriteAllText($f, (@{ 'bff-customer' = $bffKey; 'invitation-service' = $invKey } | ConvertTo-Json -Compress))
az keyvault secret set --vault-name $kv -n dev-user-service-tokens --file $f -o none; Remove-Item $f
Remove-Variable bffKey, invKey
az keyvault secret set --vault-name $kv -n dev-invitation-api-key --value (New-Key) -o none
```

The session secrets (sessions are kept in the database): a Fernet key for the stored Okta refresh token, and
an EC P-256 key that signs service tokens, with its key id. The PEM is several lines, so it goes through a
file too:

```powershell
$fk = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).Replace('+', '-').Replace('/', '_')
az keyvault secret set --vault-name $kv -n dev-session-refresh-token-keys "--value=$fk" -o none; Remove-Variable fk
$f = New-TemporaryFile
& "C:\Program Files\Git\usr\bin\openssl.exe" genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out $f
az keyvault secret set --vault-name $kv -n dev-service-token-private-key-pem --file $f -o none; Remove-Item $f
az keyvault secret set --vault-name $kv -n dev-service-token-kid --value "dev-$(Get-Date -Format yyyyMMdd)" -o none
```

`dev-jwt-secret` is no longer read by anything; leave it in the vault or delete it.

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
docker build -f services/mckesson-onboard-user-service/Dockerfile -t $acr/user-service:$tag .
docker build -f services/mckesson-onboard-invitation-service/Dockerfile -t $acr/invitation-service:$tag .
# plus bff-customer, db-migrate and web-customer (web: --build-arg VITE_OKTA_ISSUER=... VITE_OKTA_CLIENT_ID=...)
docker push $acr/user-service:$tag; docker push $acr/invitation-service:$tag
```

## 5. Deploy

The chart now creates `bff-customer-env` from Key Vault. Remove the hand-made Secret of that name first
(its values are in the vault after step 3), then deploy:

```powershell
kubectl -n $ns delete secret bff-customer-env
helm upgrade --install onboarding infra/devops/charts/onboarding -n $ns `
  -f infra/devops/values/values-customer-okta-dev.yaml --set global.registry=$acr --set-string global.imageTag=$tag `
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
- `bff-customer` calls `invitation-service` when a customer asks for a new invitation (an expired activation
  link) and to close a password reset, at `INVITATION_SERVICE_URL=http://invitation-service:8007` with the shared
  key `INVITATION_SERVICE_API_KEY`. The API accepts plain http only for invitation-service's own Service name
  (`invitation-service`, or `invitation-service.<namespace>.svc` / `.svc.cluster.local`) and a URL with nothing but
  scheme, host and port: no credentials, path or query. Any other host, including `localhost` and other dot-free
  names, must be https outside `ENVIRONMENT=local`. The qualified form is accepted for any one-label namespace;
  the short name only resolves in the pod's own namespace, so use it to keep the call there.
  - **The shared key therefore travels unencrypted between pods**, the same model as `USER_SERVICE_URL`
    (`http://user-service:8003`). The https rule existed to keep a key off the wire; plain http inside the cluster
    is a conscious trade-off, acceptable only if little can reach `invitation-service` and read that traffic.
  - **That restriction is not in place yet.** The Terraform-built clusters run Calico (`network_policy = "calico"`
    in `modules/aks`), but no NetworkPolicy object exists in the chart or in `infra/devops/cluster`, so today any
    pod in the cluster can reach `invitation-service`, and the API key is its only protection. Whether the current
    dev cluster has a policy engine at all has not been checked. Planned (a separate change): only `bff-customer`
    and the ingress controller reach `invitation-service`, and only `bff-customer` and `invitation-service` reach
    `user-service`. The ingress controller must stay allowed, because of the public route below.
- The dev team calls it through the public route below.
- The staff app (`bff-internal`) does not call `invitation-service` yet, and is not deployed.

## Public route: https://mck.dev-bounteous.com/invitationService

The same as QA: the Ingress `onboarding-invitations` (`ingress.invitationService` in the values) sends
`/invitationService` on the site's host to `invitation-service`. Its only protection is the `X-API-Key`
header (`dev-invitation-api-key`) and a rate limit of 2 requests a second per caller (the ingress keeps
callers' IPs). Anyone with the key can create Okta users and have Okta send real emails, and the free Okta
plan allows 10 active users: share the key only with the team, and invite only addresses you control.

Before invitations work:

1. **Tenants.** An invitation names a customer tenant, e.g. `PATEL_OPHTHALMOLOGY`. Run the `psql-check` Job
   (`infra/devops/jobs/psql-check.yaml`): its last section lists `onboard.tenant`. If the customer tenants are
   missing, create them. The bff image does not contain the script, so copy it into the running pod (use
   relative paths on Windows); it is idempotent:

   ```powershell
   $ctx = "aks-mckesson-onboarding-dev"
   $pod = kubectl --context $ctx -n $ns get pod -l app.kubernetes.io/name=bff-customer -o jsonpath="{.items[0].metadata.name}"
   kubectl --context $ctx -n $ns cp apps/mckesson-onboard-bff-customer/scripts/seed_customer_tenants.py "${pod}:/app/scripts/seed_customer_tenants.py"
   kubectl --context $ctx -n $ns exec $pod -- python scripts/seed_customer_tenants.py
   ```

2. **Okta app assignment.** invitation-service creates Okta users but does not assign them to the customer
   app. In the Okta org (`OKTA_ISSUER`), the app's Assignments tab must either say it is implicitly assigned,
   or the app must be assigned to the **Everyone** group.

Test, first with an empty body, which creates nothing:

```powershell
Invoke-WebRequest -Method Post -Uri https://mck.dev-bounteous.com/invitationService -ContentType "application/json" -Body '{}'
```

`{"detail":"Invalid or missing API key"}` (401) means the route works. An nginx `405 Not Allowed` means the
route is not live and the request went to the web app. Then a real invitation:

```powershell
$key = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String((kubectl --context aks-mckesson-onboarding-dev -n $ns get secret invitation-service-env -o jsonpath="{.data.INTERNAL_API_KEY}")))
$body = @{ email = "<an address you control>"; tenant_code = "PATEL_OPHTHALMOLOGY" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri https://mck.dev-bounteous.com/invitationService -Headers @{ "X-API-Key" = $key } -ContentType "application/json" -Body $body
Remove-Variable key
```

201 means Okta sent the email. The invitee creates their account from it and signs in at
`https://mck.dev-bounteous.com`; the portal places them on the customer through their tenant. Responses:
`services/mckesson-onboard-invitation-service/README.md`.

If the Okta secrets in the vault change, restart invitation-service (it reads them at startup):
`kubectl --context aks-mckesson-onboarding-dev -n $ns rollout restart deploy/invitation-service`.

## When a pod cannot read the vault

| Symptom | Cause |
| --- | --- |
| Pod stuck in `ContainerCreating`, event `FailedMount` ... `403` | Step 2 not done for that identity, or the role is not active yet (wait a few minutes) |
| `FailedMount` ... `AADSTS70021` / no matching federated identity | Federated credential subject does not match `system:serviceaccount:<namespace>:<app>` |
| `FailedMount` ... `SecretNotFound` | The secret name in the values file is not in the vault (step 3) |
| `secret "bff-customer-env" not found` in the db-migrate Job | Run it after the bff-customer pod is up (step 6) |
