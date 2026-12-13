{{/* Labels applied to metadata of every object. Selectors use only app.kubernetes.io/name. */}}
{{- define "onboarding.labels" -}}
app.kubernetes.io/part-of: mckesson
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/instance: {{ .Release.Name }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | quote }}
{{- end }}

{{/* Full image reference. Usage: include "onboarding.image" (list $ .Values.bffCustomer) */}}
{{- define "onboarding.image" -}}
{{- $root := index . 0 -}}
{{- $svc := index . 1 -}}
{{- $registry := required "global.registry is required (set by the pipeline)" $root.Values.global.registry -}}
{{- $tag := required "global.imageTag (or <service>.image.tag) is required" (default $root.Values.global.imageTag $svc.image.tag) -}}
{{- printf "%s/%s:%s" $registry $svc.image.repository $tag -}}
{{- end }}

{{/* Name of the Kubernetes Secret the API reads with envFrom ("" if none). */}}
{{- define "onboarding.bffSecretName" -}}
{{- if .Values.keyVault.enabled -}}
{{- .Values.keyVault.syncedSecretName -}}
{{- else -}}
{{- .Values.bffCustomer.existingSecret -}}
{{- end -}}
{{- end }}

{{/* Pod-spec fragment: CSI volume that makes the secrets-store driver sync Key Vault secrets. */}}
{{- define "onboarding.kvVolume" -}}
- name: keyvault
  csi:
    driver: secrets-store.csi.k8s.io
    readOnly: true
    volumeAttributes:
      secretProviderClass: bff-customer-kv
{{- end }}

{{/* Guard rails: fail the render instead of deploying an unsafe or incomplete release. */}}
{{- define "onboarding.guards" -}}
{{- $_ := required "global.environment is required (dev, qa, prod, ...)" .Values.global.environment -}}
{{- if and (contains "REPLACE-ME" (toJson .Values)) (not .Values.global.allowPlaceholders) -}}
{{- fail "the values still contain REPLACE-ME placeholders: fill in this environment's values file before deploying" -}}
{{- end -}}
{{- if hasKey .Values.bffCustomer.config "ENVIRONMENT" -}}
{{- fail "bffCustomer.config.ENVIRONMENT must not be set; it comes from global.environment" -}}
{{- end -}}
{{- /* PASSWORD_LOGIN (the dev/QA-only password sign-in, ADR-0009): never in another environment. */ -}}
{{- $configs := list (default dict .Values.bffCustomer.config) -}}
{{- range $name, $svc := .Values.services -}}
{{- $configs = append $configs (default dict $svc.config) -}}
{{- end -}}
{{- /* Same reading as the app (flag_on in session_login): trimmed, lower case. */ -}}
{{- $envOk := has (lower (trim (toString $.Values.global.environment))) (list "dev" "qa") -}}
{{- range $configs -}}
{{- if has (lower (trim (toString (get . "PASSWORD_LOGIN")))) (list "1" "true" "yes" "on") -}}
{{- if not $envOk -}}
{{- fail (printf "PASSWORD_LOGIN is only allowed when global.environment is dev or qa (it is %q)" (toString $.Values.global.environment)) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- /* The flag must not arrive as a Key Vault secret either (it would bypass the check above). */ -}}
{{- $secretLists := list (default list .Values.keyVault.secrets) -}}
{{- range $name, $svc := .Values.services -}}
{{- $secretLists = append $secretLists (default list $svc.secrets) -}}
{{- end -}}
{{- range $secretLists -}}
{{- range . -}}
{{- if and (eq (toString .envName) "PASSWORD_LOGIN") (not $envOk) -}}
{{- fail "PASSWORD_LOGIN must not be a Key Vault secret unless global.environment is dev or qa" -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- if and .Values.keyVault.enabled (or (not .Values.keyVault.name) (not .Values.keyVault.tenantId) (not .Values.keyVault.workloadIdentityClientId)) -}}
{{- fail "keyVault.enabled requires keyVault.name, keyVault.tenantId and keyVault.workloadIdentityClientId" -}}
{{- end -}}
{{- range $name, $svc := .Values.services -}}
{{- if $svc.enabled -}}
{{- if not $.Values.keyVault.enabled -}}
{{- fail (printf "services.%s needs keyVault.enabled (its secrets come from Key Vault)" $name) -}}
{{- end -}}
{{- if hasKey (default dict $svc.config) "ENVIRONMENT" -}}
{{- fail (printf "services.%s.config.ENVIRONMENT must not be set; it comes from global.environment" $name) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- with .Values.ingress.invitationService -}}
{{- if .enabled -}}
{{- if not (dig "invitation-service" "enabled" false $.Values.services) -}}
{{- fail "ingress.invitationService.enabled needs services.invitation-service.enabled" -}}
{{- end -}}
{{- if not $.Values.ingress.singleHost -}}
{{- fail "ingress.invitationService needs ingress.singleHost" -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- if .Values.internalIngress.enabled -}}
{{- if not .Values.webInternal.enabled -}}
{{- fail "internalIngress.enabled needs webInternal.enabled" -}}
{{- end -}}
{{- if not (dig "bff-internal" "enabled" false .Values.services) -}}
{{- fail "internalIngress.enabled needs services.bff-internal.enabled" -}}
{{- end -}}
{{- if and .Values.ingress.singleHost .Values.ingress.customerRoutes (eq .Values.internalIngress.host .Values.ingress.singleHost) -}}
{{- fail "internalIngress.host must differ from ingress.singleHost (both apps serve / and /auth), unless ingress.customerRoutes is false" -}}
{{- end -}}
{{- end -}}
{{- if and .Values.migration.enabled (not (include "onboarding.bffSecretName" .)) -}}
{{- fail "migration.enabled requires a secret that provides DATABASE_URL (keyVault.enabled or bffCustomer.existingSecret)" -}}
{{- end -}}
{{- end }}
