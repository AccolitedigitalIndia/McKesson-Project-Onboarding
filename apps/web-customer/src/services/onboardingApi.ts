/**
 * API service layer for the onboarding API.
 *
 * All network calls in the web app must go through this module.
 * Exception: apps/web-customer/src/lib/auth/providers uses fetch directly to acquire
 * the JWT itself — there is no token to inject at that point.
 *
 * Component tests can mock this entire module with vi.mock() without
 * needing HTTP-level mocking (MSW, fetchMock, etc.).
 */

import {
  API_PATHS,
  buildPath,
  ErrorEnvelopeSchema,
  WEB_ENV,
  type AIInsightItem,
  type Archetype,
  type CustomerProfile,
  type DeaLookupResponse,
  type AccreditationLookupResponse,
  type CreditLookupResponse,
  type DocumentUploadResponse,
  type InternalActionRequest,
  type MeResponse,
  type OnboardingStatusResponse,
  type ValidationResponse,
  type RequirementsConfigItem,
  type SaveRequest,
  type SaveResponse,
  type SubmitRequest,
  type SubmitResponse,
} from "@lasso/api-types";
import { authProvider } from "../lib/auth";

// ---------------------------------------------------------------------------
// ApiError
// ---------------------------------------------------------------------------

export class ApiError extends Error {
  readonly status: number;
  // The reference of the standard error envelope (the request's correlation id). It is meant to
  // be shown: the user quotes it to support, who finds the request in the logs. It is not
  // server error text.
  readonly reference?: string;

  // _serverDetail is intentionally discarded — server error text must not
  // reach the UI or be forwarded by logging hooks (e.g. Sentry).
  // Use error.status to map to user-facing copy in errorMessages.ts.
  constructor(status: number, _serverDetail?: string, reference?: string) {
    super(`HTTP ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.reference = reference;
  }
}

// ---------------------------------------------------------------------------
// Base fetcher
// ---------------------------------------------------------------------------

async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  // Cookie mode (server-side login): no token, the HttpOnly session cookie
  // authenticates. Mock mode: a Bearer token is attached.
  const jwt = await authProvider.getToken();

  const isFormData = options.body instanceof FormData;

  const headers: HeadersInit = {
    ...(jwt ? { Authorization: `Bearer ${jwt}` } : {}),
    // Omit Content-Type for FormData — browser must set multipart boundary.
    ...(!isFormData ? { "Content-Type": "application/json" } : {}),
    ...options.headers,
  };

  const response = await fetch(`${WEB_ENV.apiBaseUrl}${path}`, {
    ...options,
    credentials: "include",
    headers,
  });

  if (!response.ok) {
    let message = `HTTP ${response.status}`;
    let reference: string | undefined;
    try {
      const body: unknown = await response.json();
      const detail = (body as { detail?: unknown } | null)?.detail;
      if (typeof detail === "string" && detail) message = detail;
      const envelope = ErrorEnvelopeSchema.safeParse(body);
      if (envelope.success && envelope.data.error.reference) {
        reference = envelope.data.error.reference;
      }
    } catch {
      // non-JSON body — use status fallback
    }
    throw new ApiError(response.status, message, reference);
  }

  return response.json() as Promise<T>;
}

// ---------------------------------------------------------------------------
// GET endpoints — customer & onboarding
// ---------------------------------------------------------------------------

export function fetchCustomer(id: string): Promise<CustomerProfile> {
  return apiFetch<CustomerProfile>(buildPath(API_PATHS.customer, { id }));
}

export interface SignInRoute {
  audience: "staff" | "customer";
  // Relative for customers (same origin as the sign-in page), absolute for staff.
  login_url: string;
}

// Unauthenticated: tells the shared sign-in page which login to start for an email.
export function routeSignIn(email: string): Promise<SignInRoute> {
  return apiFetch<SignInRoute>(API_PATHS.authRoute, {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export function fetchMe(): Promise<MeResponse> {
  return apiFetch<MeResponse>(API_PATHS.me);
}

export function fetchCustomers(): Promise<CustomerProfile[]> {
  return apiFetch<CustomerProfile[]>(API_PATHS.customers);
}

export function fetchValidation(customerId: string): Promise<ValidationResponse> {
  return apiFetch<ValidationResponse>(buildPath(API_PATHS.validation, { customerId }));
}

export function fetchRequirementsConfig(archetype: Archetype): Promise<RequirementsConfigItem[]> {
  return apiFetch<RequirementsConfigItem[]>(
    `${API_PATHS.requirementsConfig}?archetype=${encodeURIComponent(archetype)}`,
  );
}

export function fetchInsights(customerId: string): Promise<AIInsightItem[]> {
  return apiFetch<AIInsightItem[]>(buildPath(API_PATHS.insights, { customerId }));
}

export function fetchOnboardingStatus(id: string): Promise<OnboardingStatusResponse> {
  return apiFetch<OnboardingStatusResponse>(buildPath(API_PATHS.onboardingStatus, { id }));
}

// ---------------------------------------------------------------------------
// GET endpoints — documents
// ---------------------------------------------------------------------------

export function fetchDocumentStatus(uploadId: string): Promise<DocumentUploadResponse> {
  return apiFetch<DocumentUploadResponse>(buildPath(API_PATHS.documentsStatus, { uploadId }));
}

// ---------------------------------------------------------------------------
// GET endpoints — broker verification stubs (consumed by M1 internal experience)
// ---------------------------------------------------------------------------

export function fetchBrokerDea(license: string): Promise<DeaLookupResponse> {
  return apiFetch<DeaLookupResponse>(buildPath(API_PATHS.brokersDea, { license }));
}

export function fetchBrokerAccreditation(npi: string): Promise<AccreditationLookupResponse> {
  return apiFetch<AccreditationLookupResponse>(buildPath(API_PATHS.brokersAccreditation, { npi }));
}

export function fetchBrokerCredit(taxId: string): Promise<CreditLookupResponse> {
  return apiFetch<CreditLookupResponse>(buildPath(API_PATHS.brokersCredit, { taxId }));
}

// ---------------------------------------------------------------------------
// POST endpoints
// ---------------------------------------------------------------------------

export function uploadDocument(file: File, customerId: string): Promise<DocumentUploadResponse> {
  if (!customerId) throw new ApiError(400, "customerId is required");
  const formData = new FormData();
  formData.append("file", file);
  formData.append("customer_id", customerId);
  return apiFetch<DocumentUploadResponse>(API_PATHS.documentsUpload, {
    method: "POST",
    body: formData,
  });
}

export function saveOnboardingDraft(body: SaveRequest): Promise<SaveResponse> {
  return apiFetch<SaveResponse>(API_PATHS.onboardingSave, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function submitOnboarding(body: SubmitRequest): Promise<SubmitResponse> {
  return apiFetch<SubmitResponse>(API_PATHS.onboardingSubmit, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function postInternalAction(
  submissionId: string,
  body: InternalActionRequest,
): Promise<OnboardingStatusResponse> {
  return apiFetch<OnboardingStatusResponse>(
    buildPath(API_PATHS.onboardingAction, { id: submissionId }),
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );
}
