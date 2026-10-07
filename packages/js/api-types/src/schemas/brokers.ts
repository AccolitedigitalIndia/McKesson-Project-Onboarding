import { z } from "zod";

export const DeaLookupStatusEnum = z.enum(["valid", "expired", "not_found", "invalid"]);
export type DeaLookupStatus = z.infer<typeof DeaLookupStatusEnum>;

export const AccreditationLookupStatusEnum = z.enum(["active", "inactive", "expired", "not_found"]);
export type AccreditationLookupStatus = z.infer<typeof AccreditationLookupStatusEnum>;

export const CreditLookupStatusEnum = z.enum(["good", "watch", "poor", "not_found"]);
export type CreditLookupStatus = z.infer<typeof CreditLookupStatusEnum>;

export const DeaLookupResponseSchema = z.object({
  // Bounds mirror Pydantic + path validators; keep these in sync.
  licenseNumber: z.string().max(64),
  status: DeaLookupStatusEnum,
  registrantName: z.string().nullish(),
  expiresOn: z.string().nullish(),
  source: z.string(),
  checkedAt: z.string(),
});
export type DeaLookupResponse = z.infer<typeof DeaLookupResponseSchema>;

export const AccreditationLookupResponseSchema = z.object({
  npi: z.string().max(32),
  status: AccreditationLookupStatusEnum,
  accreditingBody: z.string().nullish(),
  expiresOn: z.string().nullish(),
  source: z.string(),
  checkedAt: z.string(),
});
export type AccreditationLookupResponse = z.infer<typeof AccreditationLookupResponseSchema>;

export const CreditLookupResponseSchema = z.object({
  taxId: z.string().max(32),
  status: CreditLookupStatusEnum,
  scoreBand: z.string().nullish(),
  source: z.string(),
  checkedAt: z.string(),
});
export type CreditLookupResponse = z.infer<typeof CreditLookupResponseSchema>;
