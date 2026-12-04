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
{{- $env := required "global.environment is required (dev, qa, prod, ...)" .Values.global.environment -}}
{{- $devEnvs := list "local" "development" "dev" -}}
{{- if not (has $env $devEnvs) -}}
{{- $cfg := .Values.bffCustomer.config -}}
{{- if eq (toString (default "false" $cfg.MOCK_AUTH) | lower) "true" -}}
{{- fail (printf "MOCK_AUTH must not be true when global.environment is %q (allowed only in local|development|dev)" $env) -}}
{{- end -}}
{{- if eq (toString (default "false" $cfg.DEMO_MODE) | lower) "true" -}}
{{- fail (printf "DEMO_MODE must not be true when global.environment is %q (allowed only in local|development|dev)" $env) -}}
{{- end -}}
{{- end -}}
{{- if and (contains "REPLACE-ME" (toJson .Values)) (not .Values.global.allowPlaceholders) -}}
{{- fail "the values still contain REPLACE-ME placeholders: fill in this environment's values file before deploying" -}}
{{- end -}}
{{- if hasKey .Values.bffCustomer.config "ENVIRONMENT" -}}
{{- fail "bffCustomer.config.ENVIRONMENT must not be set; it comes from global.environment" -}}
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
{{- if and .Values.migration.enabled (not (include "onboarding.bffSecretName" .)) -}}
{{- fail "migration.enabled requires a secret that provides DATABASE_URL (keyVault.enabled or bffCustomer.existingSecret)" -}}
{{- end -}}
{{- end }}
