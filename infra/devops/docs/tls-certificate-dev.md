# TLS certificate for dev (mck.dev-bounteous.com and mck-customer.dev-bounteous.com)

How the HTTPS certificates on the dev cluster are issued and renewed. Nothing here is
automated yet: a person runs it, and IT adds one DNS record each time.

Dev has two hostnames on the same ingress IP (`4.187.181.218`), each with its own certificate and its own
A record in Route 53. The ingress picks the app by hostname:

| Hostname | App | TLS secret | TXT record IT adds |
| --- | --- | --- | --- |
| `mck.dev-bounteous.com` | staff (web-internal, bff-internal), and `/invitationService` | `onboarding-tls` | `_acme-challenge.mck` |
| `mck-customer.dev-bounteous.com` | customer (web-customer, bff-customer) | `onboarding-customer-tls` | `_acme-challenge.mck-customer` |

The steps below are written for `mck`. For `mck-customer`, use `-d mck-customer.dev-bounteous.com`, the record
name `_acme-challenge.mck-customer`, the folder `archive\mck-customer.dev-bounteous.com` and the secret name
`onboarding-customer-tls`. Both certificates expire on their own dates: note each one. If the ingress IP
changes, IT must update both A records.

## How it is set up

| Piece | `mck.dev-bounteous.com` (staff) | `mck-customer.dev-bounteous.com` (customer) |
| --- | --- | --- |
| Served by | Release `onboarding-staff` (`values/values-staff-dev.yaml`, `internalIngress.host`), plus `/invitationService` | Release `onboarding` (`values/values-customer-okta-dev.yaml`, `ingress.singleHost`), web and API on one host |
| DNS | A record `mck` → `4.187.181.218` | A record `mck-customer` → `4.187.181.218` |
| TXT record for issuing | `_acme-challenge.mck` | `_acme-challenge.mck-customer` |
| Current certificate | Issued 2 Dec 2026, **expires 2 Mar 2027**: renew from about 31 Dec 2026 | Issued 14 Dec 2026, **expires 14 Mar 2027**: renew from about 12 Feb 2027 |
| Where it lives | Kubernetes TLS Secret `onboarding-tls` | Kubernetes TLS Secret `onboarding-customer-tls` |

Both hosts share:

- **DNS zone**: `dev-bounteous.com` in AWS Route 53, managed by Bounteous IT.
- **Ingress IP**: `4.187.181.218`. AKS-managed, Static, on the `kubernetes` load balancer in the cluster's `MC_` resource group (service `app-routing-system/nginx`). Not the other IP in that group, `98.70.223.254`, which is outbound only.
- **Certificate**: Let's Encrypt, 90 days, DNS-01 validation (a TXT record IT adds by hand).
- **Secrets**: in namespace `bounteous-mack-onboard-dev` (cluster `aks-mckesson-onboarding-dev`). Created by hand, not by Helm, so `helm upgrade` never touches them.

Update the "Current certificate" row at each renewal.

**Order for a new host** (or a host moved to a new name): (1) IT adds the A record and the `_acme-challenge` TXT
record; (2) issue the certificate and create its TLS secret (below); (3) the Okta changes (sign-in redirect URI and
Trusted Origin for the host; for passkeys, an RP ID that is the host or a parent of it); (4) only then deploy. A
deploy before (1) and (2) leaves the host unreachable or serving the ingress's default certificate.

## Renew (or issue) the certificate

Renew at about day 60. Needs: Docker, `kubectl` access to the dev cluster, and someone in IT to add a DNS
record.

**1. Pick a folder outside the repo** for certbot's files. It will hold the private key: never inside the
repo, OneDrive or a chat. Reuse the same folder at each renewal.

```powershell
$le = "C:\certs\letsencrypt"
```

**2. Start the request.** The email is for Let's Encrypt account notices only. Let's Encrypt no longer
sends expiry reminders (they stopped in 2025), so the reminder in step 8 is the only one.

```powershell
docker run -it --rm -v "${le}:/etc/letsencrypt" certbot/certbot certonly --manual --preferred-challenges dns -d mck.dev-bounteous.com --agree-tos -m <your email>
```

If a certificate already exists in the folder, certbot asks what to do: choose to renew and replace it.
Certbot then prints a TXT record name and value. **Leave the window open and do not press Enter yet.** The
value is new every time.

**3. Ask IT to add the record.**

> Please add a TXT record in the `dev-bounteous.com` zone (Route 53):
> **Record name `_acme-challenge.mck`** (full name `_acme-challenge.mck.dev-bounteous.com`), type TXT,
> value `<value from certbot>`, TTL 300. Replace the old value if the record already exists.

Route 53's "Record name" box takes only the part before `dev-bounteous.com`. Entering just `_acme-challenge`
puts the record at the wrong name and validation fails.

**4. Wait until it is live.** First ask Route 53 itself, then a public resolver (Let's Encrypt checks from
the internet):

```powershell
nslookup -type=TXT _acme-challenge.mck.dev-bounteous.com ns-1204.awsdns-22.org
nslookup -type=TXT _acme-challenge.mck.dev-bounteous.com 8.8.8.8
```

Both must show exactly the value certbot printed.

**5. Press Enter in the certbot window.** It prints "Successfully received certificate" and the expiry date.

**6. Load it into the cluster.** Check the context first: it must be the dev cluster.

```powershell
kubectl config current-context   # must print aks-mckesson-onboarding-dev
# If not: az aks get-credentials -g rg-mckesson-onboarding-account-dev -n aks-mckesson-onboarding-dev --overwrite-existing
```

Use the files in `archive`, not `live`: `live` holds Linux symlinks that Windows cannot read. Each renewal
adds a new number (`fullchain1.pem`, `fullchain2.pem`, ...): take the **highest** one.

```powershell
$d = "$le\archive\mck.dev-bounteous.com"
Get-ChildItem $d    # find the highest number, set $n to it
$n = 1
kubectl -n bounteous-mack-onboard-dev create secret tls onboarding-tls --cert "$d\fullchain$n.pem" --key "$d\privkey$n.pem" --dry-run=client -o yaml | kubectl apply -f -
```

The ingress picks up the new certificate within seconds. No Helm run is needed.

**7. Check it.** Without `-k`, this must return the health response:

```powershell
curl.exe https://mck.dev-bounteous.com/api/health
```

In a browser, the padlock shows Let's Encrypt as the issuer and the new expiry date.

**8. Afterwards.** Set a reminder for 60 days from today, and note the new expiry date in the ticket. A
scheduled check that reads the live certificate works too, e.g. a daily cron job running
`openssl s_client -connect mck.dev-bounteous.com:443 -servername mck.dev-bounteous.com </dev/null | openssl x509 -noout -enddate`
and alerting when fewer than 30 days are left.

## When something goes wrong

| Symptom | Cause and fix |
| --- | --- |
| `nslookup` against Route 53 says the name does not exist | IT has not added the record yet, or added it under the wrong name (see step 3) |
| Route 53 has it, 8.8.8.8 does not | A cached "does not exist". Wait a few minutes and retry |
| Certbot: "Incorrect TXT record" | Enter was pressed too early, or the value was mistyped. Start again from step 2 (new value) |
| Browser still shows the old certificate | Wrong cluster or namespace in step 6, or browser cache (try a private window) |
| Certbot: "too many certificates" | Let's Encrypt's weekly limit for one name. Wait; add `--test-cert` to practise against their staging server |
| The site stopped resolving after a cluster change | The ingress IP changed (only if the cluster or its ingress was rebuilt). Ask IT to update the `mck` A record to the new `EXTERNAL-IP` of `kubectl -n app-routing-system get svc nginx` |

## Later: automate it

Two options, both need someone outside this team:

- **cert-manager with Route 53 access**: a cluster admin installs cert-manager, IT gives it an AWS
  credential limited to this zone, and renewal is automatic.
- **Delegated challenge**: IT adds a one-time CNAME for `_acme-challenge.mck.dev-bounteous.com` pointing to
  a zone the team controls. Renewals then need no change from IT.
