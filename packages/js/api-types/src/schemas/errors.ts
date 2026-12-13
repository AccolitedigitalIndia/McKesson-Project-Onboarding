import { z } from "zod";

// Standard unhandled-error response (ADR-0005, AC2). Mirrors
// `ErrorEnvelope` in mckesson-onboard-shared-api and `mckesson_logging.error_envelope`.
// `reference` is the request correlation ID to quote to support.
export const ErrorDetailSchema = z.object({
  code: z.string(),
  message: z.string(),
  reference: z.string(),
});
export type ErrorDetail = z.infer<typeof ErrorDetailSchema>;

export const ErrorEnvelopeSchema = z.object({ error: ErrorDetailSchema });
export type ErrorEnvelope = z.infer<typeof ErrorEnvelopeSchema>;

// A support reference is quoted on screen, so only a plain token is accepted: letters, digits and
// hyphens (the request id of the envelope, or `MCK-AUTH-12345` of a sign-in refusal), never markup.
const SUPPORT_REFERENCE = /^[A-Za-z0-9][A-Za-z0-9-]{2,63}$/;

/**
 * The support reference of an error response body: `error.reference` of the standard envelope
 * first, else a top-level `reference` (the sign-in refusals). `undefined` when there is none or
 * it is not a plain token.
 */
export function supportReferenceOf(body: unknown): string | undefined {
  const envelope = ErrorEnvelopeSchema.safeParse(body);
  const top = (body as { reference?: unknown } | null)?.reference;
  const ref = envelope.success ? envelope.data.error.reference : top;
  return typeof ref === "string" && SUPPORT_REFERENCE.test(ref) ? ref : undefined;
}
