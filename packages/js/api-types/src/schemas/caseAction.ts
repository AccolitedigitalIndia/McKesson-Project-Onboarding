import { z } from "zod";

// `POST /workflow/cases/:id/actions` (workflow-runner `routes/case_actions.py`): hold, resume or
// cancel a case, or answer one of its tasks. The runner takes the actor from the signed-in person,
// never from the body.

const reason = z.string().min(1).max(60);
const note = z.string().max(1000).optional();

export const CaseDoorInputSchema = z.discriminatedUnion("action", [
  z.object({ action: z.literal("hold"), reason, note }),
  // a resume takes no reason and no note: the runner refuses a note (422 `note_not_allowed`)
  z.object({ action: z.literal("resume") }).strict(),
  z.object({ action: z.literal("cancel"), reason, note }),
  z.object({
    action: z.literal("answer_task"),
    task_id: z.string().uuid(),
    answer: z.string().optional(),
    note,
    values: z.record(z.string(), z.unknown()).optional(),
    identifiers: z.record(z.string(), z.string()).optional(),
    owner_user_uid: z.string().uuid().optional(),
  }),
]);
export type CaseDoorInput = z.infer<typeof CaseDoorInputSchema>;

export const CaseDoorResultSchema = z.object({
  case_id: z.string().uuid(),
  action: z.enum(["hold", "resume", "cancel", "answer_task"]),
  accepted: z.boolean(),
});
export type CaseDoorResult = z.infer<typeof CaseDoorResultSchema>;
