import { test } from "../../support/fixtures";

// Staff sending an invitation from the staff app (web-internal).
//
// PLACEHOLDER: the staff app has no invite screen yet, and bff-internal has no
// invite route (as of the latest dev). Today invitations are sent by calling
// the invitation service directly; that API is covered in
// tests/api/invitation-service.spec.ts, and accepting an invitation in
// tests/ui/activation.spec.ts.
//
// These are marked fixme so the gap shows up in every report. When the screen
// is built, replace each one with a real test (sign in as staff with the
// helpers in staff-login.spec.ts, then use the invite screen).

test.describe("staff invite: sending an invitation (not built yet)", () => {
  test.fixme("an admin can invite a customer by email to a customer tenant", async () => {});
  test.fixme("the invite form rejects an invalid email address", async () => {});
  test.fixme("inviting someone who already has an account explains what to do", async () => {});
  test.fixme("re-inviting a pending person re-sends the invitation", async () => {});
  test.fixme("staff without the right role cannot send invitations", async () => {});
});
