import { z } from "zod";

import {
  AccreditationLookupStatusEnum,
  CreditLookupStatusEnum,
  DeaLookupStatusEnum,
} from "./brokers.js";

// /debug/controls' activation-failure knob. `happy` overrides the
// session record's stamped demo_failure_mode to force a clean
// activation timeline. The other three mirror DemoFailureMode but live
// as their own enum so the override surface carries the extra `happy`
// sentinel without polluting DemoFailureMode (which has on-the-wire
// SubmitRequest / OnboardingStatusResponse consumers that should never
// see "happy" as a stored value).
export const ActivationOverrideEnum = z.enum([
  "happy",
  "broker_timeout",
  "compliance_hold",
  "activation_failure",
]);
export type ActivationOverride = z.infer<typeof ActivationOverrideEnum>;

// Facilitator switchboard read by /debug/controls (B1.7). Each override
// field uses tri-state semantics where the facilitator might plausibly
// want to force happy as well as force failure:
//   - null / omitted: existing logic wins (filename triggers, sentinel
//     identifiers, payload demo_failure_mode).
//   - explicit "happy" value: override to happy path.
//   - explicit failure value: override to that failure.
// claudeTimeout is the one binary case — there's no meaningful "force
// success" for an in-flight LLM error injection.
export const DebugControlsStateSchema = z.object({
  // null = filename triggers `_REJECT.` / `_INVALID.` decide.
  // true = force every upload to issues_detected (suppress filename).
  // false = force every upload to ready (suppress filename triggers).
  documentRejection: z.boolean().nullish(),

  // Per-broker overrides. `valid` / `active` / `good` force the happy
  // response even for a sentinel id; failure values force that response
  // for any id.
  deaStatus: DeaLookupStatusEnum.nullish(),
  accreditationStatus: AccreditationLookupStatusEnum.nullish(),
  creditStatus: CreditLookupStatusEnum.nullish(),

  // When true, /intake/classify's evaluate_exception path raises
  // anthropic.APITimeoutError before hitting the SDK.
  claudeTimeout: z.boolean().default(false),

  // Server-wins override at /onboarding/{id}/status read time.
  activationFailure: ActivationOverrideEnum.nullish(),
});
export type DebugControlsState = z.infer<typeof DebugControlsStateSchema>;

// Response payload for POST /debug/reseed. Surfaces the post-reseed
// state so a facilitator can see at a glance which fixtures landed and
// how much prior in-memory data was wiped.
export const ReseedResponseSchema = z.object({
  // Count of records in _SESSION_STORE after apply_seeded_sessions runs.
  sessionsSeeded: z.number().int().nonnegative(),
  // Seeded customer ids in fixture-file order (matches the FE narrative
  // in apps/web-customer/src/lib/internal/mockCustomerReview.ts and the seed
  // JSON at apps/bff-customer/src/app/data/seed_sessions.json).
  customerIds: z.array(z.string()),
  // Pre-clear count of _UPLOAD_STORE so the response shows how much
  // upload state was discarded by the reseed.
  uploadsCleared: z.number().int().nonnegative(),
});
export type ReseedResponse = z.infer<typeof ReseedResponseSchema>;
