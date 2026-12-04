import { afterEach, describe, expect, it, vi } from "vitest";
import { hasRole, loadAccess, primaryRole } from "../access";
import { queryClient } from "../queryClient";

afterEach(() => {
  queryClient.clear();
  vi.unstubAllGlobals();
});

function respond(status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify(body), { status })),
  );
}

describe("loadAccess", () => {
  it("reads the access status", async () => {
    respond(200, { status: "granted", roles: ["admin"], name: "A", email: "a@x" });
    const access = await loadAccess();
    expect(access.status).toBe("granted");
    expect(hasRole(access, "admin")).toBe(true);
    expect(hasRole(access, "onboarding_specialist")).toBe(false);
  });

  it("reads several roles and the primary role", async () => {
    respond(200, {
      status: "granted",
      roles: ["onboarding_team_lead", "gpo_specialist"],
      primaryRole: "onboarding_team_lead",
      name: "A",
      email: "a@x",
    });
    const access = await loadAccess();
    expect(access.roles).toEqual(["onboarding_team_lead", "gpo_specialist"]);
    expect(primaryRole(access)).toBe("onboarding_team_lead");
    expect(hasRole(access, "gpo_specialist")).toBe(true);
  });

  it("drops a role it does not know and an unknown primary role", async () => {
    respond(200, {
      status: "granted",
      roles: ["chief_wizard", "mdm_specialist"],
      primaryRole: "chief_wizard",
    });
    const access = await loadAccess();
    expect(access.roles).toEqual(["mdm_specialist"]);
    expect(primaryRole(access)).toBeNull();
  });

  it("has no primary role unless access is granted", async () => {
    respond(200, { status: "role_pending", roles: [], primaryRole: "admin" });
    expect(primaryRole(await loadAccess())).toBeNull();
  });

  it("treats an unknown status as no access (fail closed)", async () => {
    respond(200, { status: "superuser", roles: ["admin"] });
    const access = await loadAccess();
    expect(access.status).toBe("no_app_access");
    expect(hasRole(access, "admin")).toBe(false);
  });

  it("surfaces HTTP errors with their status", async () => {
    respond(401, { detail: "Not authenticated" });
    await expect(loadAccess()).rejects.toMatchObject({ status: 401 });
  });
});
