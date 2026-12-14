import { describe, expect, it } from "vitest";
import { API_PATHS } from "../api";
import {
  AdminRoleAssignmentPageSchema,
  AdminRolePageSchema,
  AdminStaffPageSchema,
} from "../schemas";

describe("role administration", () => {
  it("lives under /api/admin/access, which the staff ingress and the dev proxy carry", () => {
    for (const path of [
      API_PATHS.adminAccessRoles,
      API_PATHS.adminAccessAssignments,
      API_PATHS.adminAccessStaff,
    ]) {
      expect(path.startsWith("/api/admin/access/")).toBe(true);
    }
  });

  it("reads a role page and drops what the page does not use", () => {
    const page = AdminRolePageSchema.parse({
      items: [
        {
          uid: "g1",
          group_name: "onboarding.specialist",
          role_type: "internal",
          description: null,
          is_active: true,
          created_at: "2026-01-01T00:00:00Z",
        },
      ],
      total: 1,
      limit: 100,
      offset: 0,
    });
    expect(page.items[0]).toEqual({
      uid: "g1",
      group_name: "onboarding.specialist",
      role_type: "internal",
      description: null,
      is_active: true,
    });
  });

  it("refuses a role of an unknown type and a staff list without a total", () => {
    expect(() =>
      AdminRolePageSchema.parse({
        items: [
          { uid: "g", group_name: "x", role_type: "other", description: "", is_active: true },
        ],
        total: 1,
      }),
    ).toThrow();
    expect(() => AdminStaffPageSchema.parse({ items: [] })).toThrow();
  });

  it("reads an assignment page", () => {
    const page = AdminRoleAssignmentPageSchema.parse({
      items: [{ uid: "a", user_uid: "u", group_uid: "g", tenant_uid: "t", created_by: null }],
      total: 1,
    });
    expect(page.items[0]).toEqual({ uid: "a", user_uid: "u", group_uid: "g", tenant_uid: "t" });
  });
});
