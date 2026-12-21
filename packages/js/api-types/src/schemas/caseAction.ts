import { z } from "zod";

// `POST /workflow/cases/:id/actions` (workflow-runner `routes/case_actions.py`): hold, resume or
// cancel a case, or answer one of its tasks. The runner takes the actor from the signed-in person,
// never from the body.

const reason = z.string().min(1).max(60);
const note = z.string().max(1000).optional();

export const CaseActionInputSchema = z.discriminatedUnion("action", [
  z.object({ action: z.literal("hold"), reason, note }),
  z.object({ action: z.literal("resume"), note }),
  z.object({ action: z.literal("cancel"), reason, note }),
  z.object({
    action: z.literal("answer_task"),
    task_id: z.string().min(1),
    answer: z.string().optional(),
    note,
    values: z.record(z.string(), z.unknown()).optional(),
    identifiers: z.record(z.string(), z.string()).optional(),
    owner_user_uid: z.string().optional(),
  }),
]);
export type CaseActionInput = z.infer<typeof CaseActionInputSchema>;

export const CaseActionResultSchema = z.object({
  case_id: z.string(),
  action: z.enum(["hold", "resume", "cancel", "answer_task"]),
  accepted: z.boolean(),
});
export type CaseActionResult = z.infer<typeof CaseActionResultSchema>;
