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
