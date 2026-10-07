import { z } from "zod";

export const ACCEPTED_DOCUMENT_EXTENSIONS = [
  ".pdf",
  ".doc",
  ".docx",
  ".png",
  ".jpg",
  ".jpeg",
] as const;

export const DocumentUploadStatusEnum = z.enum([
  "accepted",
  "validating",
  "ready",
  "issues_detected",
]);
export type DocumentUploadStatus = z.infer<typeof DocumentUploadStatusEnum>;

export const DocumentUploadResponseSchema = z.object({
  uploadId: z.string(),
  customerId: z.string().nullish(),
  filename: z.string(),
  contentType: z.string(),
  sizeBytes: z.number().int().nonnegative(),
  status: DocumentUploadStatusEnum,
  issues: z.array(z.string().max(500)).default([]),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type DocumentUploadResponse = z.infer<typeof DocumentUploadResponseSchema>;
