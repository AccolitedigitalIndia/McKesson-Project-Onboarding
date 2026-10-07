import * as pulumi from "@pulumi/pulumi";
import * as app from "@pulumi/azure-native/app";
import * as authorization from "@pulumi/azure-native/authorization";
import * as containerregistry from "@pulumi/azure-native/containerregistry";
import * as managedidentity from "@pulumi/azure-native/managedidentity";
import * as operationalinsights from "@pulumi/azure-native/operationalinsights";
import * as resources from "@pulumi/azure-native/resources";
import * as web from "@pulumi/azure-native/web";
import * as random from "@pulumi/random";

const config = new pulumi.Config();
const registryName = config.require("registryName");
const swaLocation = config.get("swaLocation") ?? "eastus2";
const apiImage = config.get("apiImage");
const anthropicApiKey = config.getSecret("anthropic_api_key");
const demoMode = config.getBoolean("demoMode") ?? false;
const mockAuth = config.getBoolean("mockAuth") ?? false;

// Supabase configuration. Both values are public (the project ref is the
// subdomain of supabase.co; the publishable key is the API key meant to
// be embedded in the SPA bundle). Leaving supabaseProjectRef unset keeps
// the stack on mock auth; setting both values flips the API to JWKS-based
// verification and the web bundle to the Supabase magic-link flow.
const supabaseProjectRef = config.get("supabaseProjectRef");
const supabasePublishableKey = config.get("supabasePublishableKey");
const supabaseUrl = supabaseProjectRef ? `https://${supabaseProjectRef}.supabase.co` : undefined;
const supabaseConfigured = Boolean(supabaseProjectRef && supabasePublishableKey);
// Client-side complement to Supabase's "Allow new users to sign up" project
// setting. Both must be true for self-register to work; defaults false.
const allowSignup = config.getBoolean("allowSignup") ?? false;

// Azure Communication Services Email — PoC ONLY. The ACS + Email
// Communication Services + Azure-managed domain are provisioned in the
// portal (not codified here yet); this block only plumbs the
// connection string + sender into the Container App so the deployed
// API can send invite emails. Set via:
//   pulumi config set --secret acsConnectionString "endpoint=...;accesskey=..."
//   pulumi config set acsSenderAddress "DoNotReply@<guid>.azurecomm.net"
// Leaving either unset keeps the deployed env on "no email send"
// without breaking anything — the route falls back to emailSendStatus:
// "failed" with a structured log entry.
const acsConnectionString = config.getSecret("acsConnectionString");
const acsSenderAddress = config.get("acsSenderAddress");

const project = "lasso";
const env = "dev";

// AcrPull is a built-in Azure role; its GUID is stable across subs/tenants.
const ACR_PULL_ROLE_ID =
  "/providers/Microsoft.Authorization/roleDefinitions/7f951dda-4ed3-4680-a7ca-43fe172d538d";

const resourceGroup = new resources.ResourceGroup("rg", {
  resourceGroupName: `rg-${project}-${env}`,
});

const acr = new containerregistry.Registry("acr", {
  registryName,
  resourceGroupName: resourceGroup.name,
  location: resourceGroup.location,
  sku: { name: "Basic" },
  adminUserEnabled: false,
});

const appIdentity = new managedidentity.UserAssignedIdentity("api-identity", {
  resourceName: `id-${project}-api-${env}`,
  resourceGroupName: resourceGroup.name,
  location: resourceGroup.location,
});

const acrPullAssignment = new authorization.RoleAssignment("acr-pull", {
  scope: acr.id,
  roleDefinitionId: ACR_PULL_ROLE_ID,
  principalId: appIdentity.principalId,
  principalType: "ServicePrincipal",
});

const law = new operationalinsights.Workspace("law", {
  workspaceName: `law-${project}-${env}`,
  resourceGroupName: resourceGroup.name,
  location: resourceGroup.location,
  sku: { name: "PerGB2018" },
  retentionInDays: 30,
});

const lawKeys = operationalinsights.getSharedKeysOutput({
  resourceGroupName: resourceGroup.name,
  workspaceName: law.name,
});

const containerEnv = new app.ManagedEnvironment("env", {
  environmentName: `cae-${project}-${env}`,
  resourceGroupName: resourceGroup.name,
  location: resourceGroup.location,
  appLogsConfiguration: {
    destination: "log-analytics",
    logAnalyticsConfiguration: {
      customerId: law.customerId,
      sharedKey: lawKeys.apply((k) => k.primarySharedKey!),
    },
  },
});

const swa = new web.StaticSite("web", {
  name: `swa-${project}-web-${env}`,
  resourceGroupName: resourceGroup.name,
  location: swaLocation,
  sku: { name: "Free", tier: "Free" },
  buildProperties: {},
});

const swaSecrets = web.listStaticSiteSecretsOutput({
  name: swa.name,
  resourceGroupName: resourceGroup.name,
});

const swaUrl = pulumi.interpolate`https://${swa.defaultHostname}`;

// Stable random secret used to sign mock Okta JWTs. Persists in Pulumi state;
// rotates only when the RandomPassword resource is replaced.
const jwtSecret = new random.RandomPassword("jwt-secret", {
  length: 48,
  special: false,
});

// Guard against accidental Container App deletion. Pulumi's declarative
// model means an absent resource declaration == delete-this-resource on
// the next `up`. If `apiImage` is unconfigured but a Container App
// already exists in state, silently skipping the setup below would tear
// it down. Fail loud instead so the operator must explicitly set apiImage.
if (!apiImage) {
  throw new Error(
    "apiImage config is required. Run: pulumi config set apiImage <acr-image-ref> " +
      "(e.g. acrlassodev.azurecr.io/lasso-api:<sha>). The deploy pipeline normally " +
      "sets this automatically via `pulumi config set apiImage` before `pulumi up`.",
  );
}

// TS narrows apiImage to `string` after the throw above; no `!` needed.
type EnvVar = {
  name: string;
  value?: pulumi.Input<string>;
  secretRef?: string;
};
type Secret = { name: string; value: pulumi.Input<string> };

// When Supabase is configured it takes precedence over the mockAuth config
// toggle — the two should never be simultaneously active, and deriving
// from the single source (supabaseProjectRef + supabasePublishableKey) prevents
// the misconfiguration.
const effectiveMockAuth = supabaseConfigured ? false : mockAuth;

const envVars: EnvVar[] = [
  { name: "ENVIRONMENT", value: "development" },
  { name: "DEMO_MODE", value: demoMode ? "true" : "false" },
  { name: "MOCK_AUTH", value: effectiveMockAuth ? "true" : "false" },
  { name: "LOG_FORMAT", value: "json" },
  { name: "SERVICE_NAME", value: "api" },
  { name: "CORS_ORIGINS", value: swaUrl },
  { name: "JWT_SECRET", secretRef: "jwt-secret" },
  // PoC ONLY — origin used to build the link embedded in the ACS
  // invite email. Deployed stacks point at the SWA; local dev defaults
  // to Vite (localhost:5173) inside the API itself.
  { name: "WEB_APP_URL", value: swaUrl },
];
const secrets: Secret[] = [{ name: "jwt-secret", value: pulumi.secret(jwtSecret.result) }];
if (anthropicApiKey) {
  secrets.push({ name: "anthropic-api-key", value: anthropicApiKey });
  envVars.push({ name: "ANTHROPIC_API_KEY", secretRef: "anthropic-api-key" });
}
if (acsConnectionString) {
  secrets.push({ name: "acs-connection-string", value: acsConnectionString });
  envVars.push({ name: "ACS_CONNECTION_STRING", secretRef: "acs-connection-string" });
}
if (acsSenderAddress) {
  envVars.push({ name: "ACS_SENDER_ADDRESS", value: acsSenderAddress });
}
if (supabaseConfigured && supabaseUrl) {
  envVars.push(
    { name: "OIDC_JWKS_URL", value: `${supabaseUrl}/auth/v1/.well-known/jwks.json` },
    { name: "OIDC_ISSUER", value: `${supabaseUrl}/auth/v1` },
    { name: "OIDC_AUDIENCE", value: "authenticated" },
  );
}

const api = new app.ContainerApp(
  "api",
  {
    // Container App name intentionally omits the `-${env}` suffix that
    // other resources use. The env distinction is already carried in
    // the parent ManagedEnvironment's randomized defaultDomain (e.g.
    // ca-lasso-api.thankfulbeach-f6139ba0.eastus.azurecontainerapps.io),
    // so appending -dev here is redundant. Renaming would also change
    // the public FQDN, which the SPA bakes in at build time.
    containerAppName: `ca-${project}-api`,
    resourceGroupName: resourceGroup.name,
    location: resourceGroup.location,
    environmentId: containerEnv.id,
    identity: {
      type: "UserAssigned",
      userAssignedIdentities: [appIdentity.id],
    },
    configuration: {
      ingress: {
        external: true,
        targetPort: 8000,
        transport: "auto",
        traffic: [{ weight: 100, latestRevision: true }],
        allowInsecure: false,
      },
      registries: [
        {
          server: acr.loginServer,
          identity: appIdentity.id,
        },
      ],
      secrets,
    },
    template: {
      containers: [
        {
          name: "api",
          image: apiImage,
          resources: { cpu: 0.5, memory: "1.0Gi" },
          env: envVars,
          probes: [
            {
              type: "Liveness",
              httpGet: { path: "/health", port: 8000 },
              initialDelaySeconds: 5,
              periodSeconds: 30,
            },
            {
              type: "Readiness",
              httpGet: { path: "/health", port: 8000 },
              initialDelaySeconds: 2,
              periodSeconds: 10,
            },
          ],
        },
      ],
      scale: { minReplicas: 1, maxReplicas: 1 },
    },
  },
  { dependsOn: [acrPullAssignment] },
);
const apiFqdn = pulumi.interpolate`${api.name}.${containerEnv.defaultDomain}`;

export const resourceGroupName = resourceGroup.name;
export const acrLoginServer = acr.loginServer;
export const swaDefaultHostname = swa.defaultHostname;
export const swaUrlOut = swaUrl;
export const swaDeployToken = pulumi.secret(swaSecrets.properties.apply((p) => p!.apiKey!));
export const apiUrl = pulumi.interpolate`https://${apiFqdn}`;
export const apiImageDeployed = apiImage;
export const authProviderOut = supabaseConfigured ? "supabase" : "mock";
export const supabaseUrlOut = supabaseUrl ?? "";
export const supabasePublishableKeyOut = supabasePublishableKey ?? "";
export const allowSignupOut = allowSignup ? "true" : "false";
