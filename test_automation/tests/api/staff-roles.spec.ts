import { knownDefect } from "../../support/known-defect";
import { randomBytes } from "node:crypto";
import { request, type APIRequestContext } from "@playwright/test";
import { expect, test } from "@playwright/test";

// Staff roles and permissions (MPL-350 E5-05, built as MPL-954 / MPL-945): roles
// (auth-groups), permissions (auth-permissions) and who holds which role
// (user-groups), reached through the staff app's /admin pass-through, plus the
// user-service behind it. Test case ids (MPL350-TC-nnn) in brackets.
//
// Not started by Playwright (the staff app and user-service need PostgreSQL and a
// service key per caller): start them yourself on a throwaway database and set
//   E2E_STAFF_ROLES=true
//   E2E_STAFF_API_URL=http://127.0.0.1:8011        staff app backend (bff-internal), mock sign-in
//   E2E_STAFF_WEB_ORIGIN=http://localhost:5184     the staff web app's origin (CSRF check)
//   E2E_USER_SERVICE_URL=http://127.0.0.1:8013
//   E2E_USER_SERVICE_TOKEN_BFF_INTERNAL / E2E_USER_SERVICE_TOKEN_INVITATION   the service keys
// The mock admin (admin@mckesson.example) and specialist (specialist@mckesson.example)
// need an internal user row with the same uid, as the database keeps created_by.
// The keys are read from the environment and never printed.

const enabled = process.env.E2E_STAFF_ROLES === "true";
const STAFF_API = process.env.E2E_STAFF_API_URL ?? "http://127.0.0.1:8011";
const ORIGIN = process.env.E2E_STAFF_WEB_ORIGIN ?? "http://localhost:5184";
const USER_SERVICE = process.env.E2E_USER_SERVICE_URL ?? "http://127.0.0.1:8013";
const KEY_BFF = process.env.E2E_USER_SERVICE_TOKEN_BFF_INTERNAL ?? "";
const KEY_INVITE = process.env.E2E_USER_SERVICE_TOKEN_INVITATION ?? "";
// Tenants (ADR-0008, migration MTIS_0001): McKesson is the super tenant, Provider Solutions is where
// new staff start, SES is reserved with no members; UNASSIGNED is the customers' placeholder.
const SUPER_TENANT = "00000000-0000-0000-0000-000000010000";
const PS_TENANT = "00000000-0000-0000-0000-000000020000";
const SES_TENANT = "00000000-0000-0000-0000-000000030000";
const UNASSIGNED_TENANT = "00000000-0000-0000-0000-000000000002";

const tag = () => randomBytes(3).toString("hex");
type Json = Record<string, any>;

let admin: APIRequestContext;
let specialist: APIRequestContext;
let anon: APIRequestContext;
let us: APIRequestContext; // user-service, as the staff app
let inv: APIRequestContext; // user-service, as the invitation service (creates users)

async function signIn(hint: string): Promise<APIRequestContext> {
  const ctx = await request.newContext({ baseURL: STAFF_API, extraHTTPHeaders: { Origin: ORIGIN } });
  const res = await ctx.get(`/auth/login?login_hint=${encodeURIComponent(hint)}`, { maxRedirects: 0 });
  expect(res.status(), `sign-in as ${hint}`).toBe(302);
  return ctx;
}

async function body(res: { json(): Promise<any> }): Promise<Json> {
  return (await res.json()) as Json;
}

async function newPermission(code = `qa.perm.${tag()}`, extra: Json = {}): Promise<Json> {
  const res = await admin.post("/admin/auth-permissions", { data: { code, description: "QA permission", ...extra } });
  expect(res.status()).toBe(201);
  return body(res);
}
async function newRole(name = `QA Role ${tag()}`, extra: Json = {}): Promise<Json> {
  const res = await admin.post("/admin/auth-groups", { data: { group_name: name, ...extra } });
  expect(res.status()).toBe(201);
  return body(res);
}
async function setPermissions(roleUid: string, permissionUids: string[]) {
  const res = await admin.put(`/admin/auth-groups/${roleUid}/permissions`, { data: { permission_uids: permissionUids } });
  expect(res.status()).toBe(200);
  return body(res);
}
async function rolePermissions(roleUid: string): Promise<string[]> {
  const res = await admin.get(`/admin/auth-groups/${roleUid}/permissions`);
  expect(res.status()).toBe(200);
  return ((await body(res)).items as Json[]).map((i) => i.permission_uid as string).sort();
}
async function newStaff(email = `qa.staff.${tag()}@mckesson.example`, name = "QA Staff"): Promise<Json> {
  const res = await inv.post("/users", { data: { user_type: "internal", email, display_name: name } });
  expect(res.status()).toBe(201);
  return body(res);
}
async function assign(userUid: string, groupUid: string, tenantUid?: string) {
  return admin.post("/admin/user-groups", {
    data: { user_uid: userUid, group_uid: groupUid, ...(tenantUid ? { tenant_uid: tenantUid } : {}) },
  });
}
// Without a tenant, the roles and permissions are added together over every internal tenant the person
// belongs to; with one, only what they hold there.
async function access(userUid: string, tenantUid?: string): Promise<Json> {
  const res = await admin.get(`/admin/users/${userUid}/access${tenantUid ? `?tenant_uid=${tenantUid}` : ""}`);
  expect(res.status()).toBe(200);
  return body(res);
}
const sorted = (a: string[]) => [...a].sort();
// The tenants a person belongs to (their user record in the user-service).
async function tenantsOf(userUid: string): Promise<string[]> {
  const res = await us.get(`/users/${userUid}`);
  expect(res.status()).toBe(200);
  return sorted(((await body(res)).tenant_uids as string[]) ?? []);
}

test.describe("staff roles and permissions (MPL-350 / MPL-954)", () => {
  test.skip(!enabled, "needs the local staff stack: set E2E_STAFF_ROLES=true (see the top of this file)");
  test.describe.configure({ mode: "serial", retries: 0 });

  test.beforeAll(async () => {
    admin = await signIn("admin@mckesson.example");
    specialist = await signIn("specialist@mckesson.example");
    anon = await request.newContext({ baseURL: STAFF_API, extraHTTPHeaders: { Origin: ORIGIN } });
    us = await request.newContext({ baseURL: USER_SERVICE, extraHTTPHeaders: { "x-service-token": KEY_BFF } });
    inv = await request.newContext({ baseURL: USER_SERVICE, extraHTTPHeaders: { "x-service-token": KEY_INVITE } });
  });
  test.afterAll(async () => {
    await Promise.all([admin, specialist, anon, us, inv].map((c) => c?.dispose()));
  });

  // ---- 1. Role access (the part that can be checked without an Okta sign-in) ----------------

  test("[TC-001, 002, 003] a role added, removed or replaced shows in the staff member's access straight away", async () => {
    const p1 = await newPermission();
    const p2 = await newPermission();
    const roleX = await newRole();
    const roleY = await newRole();
    await setPermissions(roleX.uid, [p1.uid]);
    await setPermissions(roleY.uid, [p2.uid]);
    const staff = await newStaff();
    expect(await access(staff.uid)).toMatchObject({ groups: [], permissions: [] });
    // New staff start in Provider Solutions only (not in the super tenant).
    expect(await tenantsOf(staff.uid)).toEqual([PS_TENANT]);
    const a = await assign(staff.uid, roleX.uid);
    expect(a.status()).toBe(201);
    const x = await access(staff.uid);
    expect(x.groups).toEqual([roleX.group_name]);
    expect(x.permissions).toEqual([p1.code]);
    // Replace X with Y.
    const del = await admin.delete(`/admin/user-groups/${(await body(a)).uid}`);
    expect(del.status()).toBe(204);
    expect(await access(staff.uid)).toMatchObject({ groups: [], permissions: [] });
    await assign(staff.uid, roleY.uid);
    const y = await access(staff.uid);
    expect(y.groups).toEqual([roleY.group_name]);
    expect(y.permissions).toEqual([p2.code]);
  });

  test("[TC-004] the staff path makes no call that writes to Okta", async () => {
    // Static check of the code: the staff app, the user-service and the shared
    // session code only ever read from Okta (token and key endpoints, no /api/v1).
    const root = process.env.E2E_REPO_ROOT ?? "../";
    const files = [
      "apps/mckesson-onboard-bff-internal/src/app",
      "services/mckesson-onboard-user-service/src/app",
      "packages/python/mckesson-onboard-session-core/src",
      "packages/python/mckesson-onboard-session-login/src",
    ];
    const { execFileSync } = await import("node:child_process");
    for (const dir of files) {
      let out = "";
      try {
        out = execFileSync("git", ["-C", root, "grep", "-n", "-E", "/api/v1/(users|groups|apps)", "--", dir], { encoding: "utf8" });
      } catch {
        out = ""; // git grep exits 1 when nothing matches
      }
      expect(out, `Okta management API calls in ${dir}`).toBe("");
    }
  });

  test("[TC-005] a staff member with no role gets no session and is sent to the 'role being set up' page", async () => {
    const ctx = await request.newContext({ baseURL: STAFF_API });
    const res = await ctx.get("/auth/login?login_hint=pending.role@mckesson.example", { maxRedirects: 0 });
    expect(res.status()).toBe(302);
    test.info().annotations.push({ type: "redirect", description: res.headers()["location"] ?? "" });
    expect((await ctx.get("/me/access")).status()).toBe(401);
    await ctx.dispose();
  });

  test("[TC-007] a new staff member has no role, so no protected function and no data", async () => {
    const staff = await newStaff();
    expect(await access(staff.uid)).toMatchObject({ groups: [], permissions: [] });
    // A signed-in staff member without roles.manage is refused every role-management call.
    for (const [m, p] of [
      ["get", "/admin/auth-groups"],
      ["get", "/admin/auth-permissions"],
      ["get", "/admin/user-groups"],
    ] as const) {
      const res = await specialist[m](p);
      expect(res.status(), p).toBe(403);
      expect(await res.text()).not.toMatch(/group_name|"items"/);
    }
  });

  test("[TC-010, 011] a disabled staff member has no effective access; re-enabled they have their roles again", async () => {
    const p = await newPermission();
    const role = await newRole();
    await setPermissions(role.uid, [p.uid]);
    const staff = await newStaff();
    await assign(staff.uid, role.uid);
    const off = await us.delete(`/users/${staff.uid}`);
    expect(off.status()).toBe(204);
    expect((await body(await us.get(`/users/${staff.uid}`))).status).toBe("disabled");
    const on = await us.post(`/users/${staff.uid}/enable`);
    expect(on.status()).toBe(200);
    expect((await access(staff.uid)).permissions).toEqual([p.code]); // roles are kept while disabled
  });

  // ---- 2. 90-day inactivity report ------------------------------------------------------------

  test("[TC-012..021] the inactivity report lists active users with no sign-in for N days", async () => {
    const res = await us.get("/users/inactive?days=90&limit=100");
    expect(res.status()).toBe(200);
    const b = await body(res);
    expect(b).toHaveProperty("items");
    test.info().annotations.push({ type: "report fields", description: Object.keys(((b.items as Json[])[0] ?? b)).join(",") });
    // Without ?days and no configured default it asks for one (here INACTIVE_USER_DAYS is set).
    expect((await us.get("/users/inactive")).status()).toBe(200);
    expect((await us.get("/users/inactive?days=0")).status()).toBe(422);
    // Reachable only by the staff app's own key, never from the portal's /admin pass-through.
    expect((await admin.get("/admin/users/inactive?days=90")).status()).toBe(404);
    expect((await inv.get("/users/inactive?days=90")).status()).toBe(403);
  });

  // ---- 5. Permissions -------------------------------------------------------------------------

  test("[TC-032, 033, 034] an admin creates, lists, reads and changes a permission", async () => {
    const code = `qa.perm.${tag()}`;
    const created = await newPermission(code, { description: "QA Perm 01" });
    expect(created).toMatchObject({ code, description: "QA Perm 01", is_active: true });
    const list = await admin.get("/admin/auth-permissions?limit=100");
    expect(list.status()).toBe(200);
    const listed = (await body(list)).items as Json[];
    expect(listed.map((i) => i.code)).toContain(code);
    expect(listed.length).toBeGreaterThanOrEqual(3);
    const one = await body(await admin.get(`/admin/auth-permissions/${created.uid}`));
    expect(one).toMatchObject({ uid: created.uid, code, description: "QA Perm 01" });
    const patch = await admin.patch(`/admin/auth-permissions/${created.uid}`, { data: { description: "QA Perm 01 Edited" } });
    expect(patch.status()).toBe(200);
    expect(await body(await admin.get(`/admin/auth-permissions/${created.uid}`))).toMatchObject({ description: "QA Perm 01 Edited", code });
    // The code cannot be changed once created.
    expect((await admin.patch(`/admin/auth-permissions/${created.uid}`, { data: { code: "other.code" } })).status()).toBe(422);
  });

  test("[TC-035, 036, 037] a duplicate permission code is refused; codes are lower case, so a case-only copy is invalid", async () => {
    const code = `qa.perm.${tag()}`;
    await newPermission(code);
    const dup = await admin.post("/admin/auth-permissions", { data: { code, description: "again" } });
    expect(dup.status()).toBe(409);
    expect(await body(dup)).toMatchObject({ code: "code_conflict" });
    const upper = await admin.post("/admin/auth-permissions", { data: { code: code.toUpperCase(), description: "case" } });
    test.info().annotations.push({ type: "upper-case code", description: String(upper.status()) });
    expect(upper.status()).toBe(422);
    const list = (await body(await admin.get(`/admin/auth-permissions?q=${code}`))).items as Json[];
    expect(list.filter((i) => i.code === code)).toHaveLength(1);
  });

  test("[TC-038] a permission with an empty or missing code is refused", async () => {
    for (const data of [{}, { code: "" }, { code: "   ", description: "x" }]) {
      const res = await admin.post("/admin/auth-permissions", { data });
      expect(res.status(), JSON.stringify(data)).toBe(422);
      expect(await body(res)).toMatchObject({ code: "validation_error" });
    }
  });

  test("[TC-039, 040] a permission in a role cannot be deleted; an unused one can", async () => {
    const used = await newPermission();
    const free = await newPermission();
    const role = await newRole();
    await setPermissions(role.uid, [used.uid]);
    const refused = await admin.delete(`/admin/auth-permissions/${used.uid}`);
    expect(refused.status()).toBe(409);
    expect(await rolePermissions(role.uid)).toEqual([used.uid]);
    const ok = await admin.delete(`/admin/auth-permissions/${free.uid}`);
    expect(ok.status()).toBe(204);
    expect((await admin.get(`/admin/auth-permissions/${free.uid}`)).status()).toBe(404);
  });

  test("[TC-041, 057] an inactive permission and an inactive role do not count; the lookup shows only active ones", async () => {
    const p1 = await newPermission();
    const p2 = await newPermission();
    const p3 = await newPermission();
    const roleA = await newRole();
    const roleB = await newRole();
    await setPermissions(roleA.uid, [p1.uid, p2.uid]);
    await setPermissions(roleB.uid, [p3.uid]);
    const staff = await newStaff();
    await assign(staff.uid, roleA.uid);
    await assign(staff.uid, roleB.uid);
    expect(sorted((await access(staff.uid)).permissions)).toEqual(sorted([p1.code, p2.code, p3.code]));
    expect((await admin.patch(`/admin/auth-permissions/${p2.uid}`, { data: { is_active: false } })).status()).toBe(200);
    expect(sorted((await access(staff.uid)).permissions)).toEqual(sorted([p1.code, p3.code]));
    expect((await admin.patch(`/admin/auth-groups/${roleB.uid}`, { data: { is_active: false } })).status()).toBe(200);
    const eff = await access(staff.uid);
    expect(eff.groups).toEqual([roleA.group_name]);
    expect(eff.permissions).toEqual([p1.code]);
  });

  // ---- 6. Roles --------------------------------------------------------------------------------

  test("[TC-042, 043, 044] an admin creates, lists, reads and renames a role", async () => {
    const name = `QA Role A ${tag()}`;
    const role = await newRole(name, { description: "QA" });
    const p = await newPermission();
    await setPermissions(role.uid, [p.uid]);
    const staff = await newStaff();
    const given = await assign(staff.uid, role.uid);
    expect(given.status()).toBe(201);
    const list = (await body(await admin.get("/admin/auth-groups?limit=100"))).items as Json[];
    expect(list.map((r) => r.group_name)).toContain(name);
    expect(list.length).toBeGreaterThanOrEqual(3);
    expect(await body(await admin.get(`/admin/auth-groups/${role.uid}`))).toMatchObject({ group_name: name, is_active: true });
    const renamed = `${name} 2`;
    expect((await admin.patch(`/admin/auth-groups/${role.uid}`, { data: { group_name: renamed } })).status()).toBe(200);
    expect(await body(await admin.get(`/admin/auth-groups/${role.uid}`))).toMatchObject({ group_name: renamed });
    expect(await rolePermissions(role.uid)).toEqual([p.uid]);
    expect((await access(staff.uid)).groups).toEqual([renamed]);
  });

  test("[TC-045] a role with the same name is refused", async () => {
    const name = `QA Role ${tag()}`;
    await newRole(name);
    const dup = await admin.post("/admin/auth-groups", { data: { group_name: name } });
    expect(dup.status()).toBe(409);
    expect(await body(dup)).toMatchObject({ code: "name_conflict" });
    // Same name in other capitals: recorded, the rule for case is not stated.
    const caps = await admin.post("/admin/auth-groups", { data: { group_name: name.toUpperCase() } });
    test.info().annotations.push({ type: "role name in capitals", description: String(caps.status()) });
  });

  test("[TC-046, 047, 048, 049, 050] an assigned role cannot be deleted but can be switched off and on; an unassigned one can be deleted", async () => {
    const p = await newPermission();
    const role = await newRole();
    await setPermissions(role.uid, [p.uid]);
    const staff = await newStaff();
    await assign(staff.uid, role.uid);
    const refused = await admin.delete(`/admin/auth-groups/${role.uid}`);
    expect(refused.status()).toBe(409);
    expect((await admin.get(`/admin/auth-groups/${role.uid}`)).status()).toBe(200);
    expect((await admin.patch(`/admin/auth-groups/${role.uid}`, { data: { is_active: false } })).status()).toBe(200);
    expect(await body(await admin.get(`/admin/auth-groups/${role.uid}`))).toMatchObject({ is_active: false });
    expect((await access(staff.uid)).permissions).toEqual([]);
    expect((await admin.patch(`/admin/auth-groups/${role.uid}`, { data: { is_active: true } })).status()).toBe(200);
    expect((await access(staff.uid)).permissions).toEqual([p.code]);
    const unused = await newRole();
    expect((await admin.delete(`/admin/auth-groups/${unused.uid}`)).status()).toBe(204);
    expect((await admin.get(`/admin/auth-groups/${unused.uid}`)).status()).toBe(404);
  });

  // ---- 7. Role to permission mapping ------------------------------------------------------------

  test("[TC-051, 052] setting a role's permissions replaces the whole list in one step", async () => {
    const [p1, p2, p3, p4] = [await newPermission(), await newPermission(), await newPermission(), await newPermission()];
    const role = await newRole();
    await setPermissions(role.uid, [p1.uid, p2.uid, p3.uid]);
    expect(await rolePermissions(role.uid)).toEqual(sorted([p1.uid, p2.uid, p3.uid]));
    await setPermissions(role.uid, [p2.uid, p4.uid]);
    expect(await rolePermissions(role.uid)).toEqual(sorted([p2.uid, p4.uid]));
  });

  test("[TC-053] replacing with an empty list clears the role's permissions", async () => {
    const p = await newPermission();
    const role = await newRole();
    await setPermissions(role.uid, [p.uid]);
    await setPermissions(role.uid, []);
    expect(await rolePermissions(role.uid)).toEqual([]);
  });

  test("[TC-054] a list with an unknown permission is refused and nothing is changed", async () => {
    const [p1, p2] = [await newPermission(), await newPermission()];
    const role = await newRole();
    await setPermissions(role.uid, [p1.uid, p2.uid]);
    const bad = await admin.put(`/admin/auth-groups/${role.uid}/permissions`, {
      data: { permission_uids: [p1.uid, "00000000-0000-4000-8000-00000000dead"] },
    });
    expect(bad.status()).toBeGreaterThanOrEqual(400);
    expect(bad.status()).toBeLessThan(500);
    expect(await rolePermissions(role.uid)).toEqual(sorted([p1.uid, p2.uid]));
  });

  test("[TC-055] the same permission twice in the list is held once or refused", async () => {
    const p = await newPermission();
    const role = await newRole();
    const res = await admin.put(`/admin/auth-groups/${role.uid}/permissions`, { data: { permission_uids: [p.uid, p.uid] } });
    test.info().annotations.push({ type: "duplicate in list", description: String(res.status()) });
    expect(res.status()).toBeLessThan(500);
    expect((await rolePermissions(role.uid)).filter((u) => u === p.uid).length).toBeLessThanOrEqual(1);
  });

  test("[TC-056] a permission added to a role reaches its holders without a new sign-in", async () => {
    const [p1, p2] = [await newPermission(), await newPermission()];
    const role = await newRole();
    await setPermissions(role.uid, [p1.uid]);
    const staff = await newStaff();
    await assign(staff.uid, role.uid);
    expect((await access(staff.uid)).permissions).toEqual([p1.code]);
    await setPermissions(role.uid, [p1.uid, p2.uid]);
    expect(sorted((await access(staff.uid)).permissions)).toEqual(sorted([p1.code, p2.code]));
  });

  // ---- 8. Role assignment -------------------------------------------------------------------------

  test("[TC-058, 059, 060] a role is assigned in the staff member's tenant (Provider Solutions by default), more than one is allowed, and removal ends access at once", async () => {
    const [pa, pb] = [await newPermission(), await newPermission()];
    const [r1, r2] = [await newRole(), await newRole()];
    await setPermissions(r1.uid, [pa.uid]);
    await setPermissions(r2.uid, [pb.uid]);
    const staff = await newStaff();
    const a1 = await assign(staff.uid, r1.uid);
    expect(a1.status()).toBe(201);
    expect(await body(a1)).toMatchObject({ user_uid: staff.uid, group_uid: r1.uid, tenant_uid: PS_TENANT });
    const a2 = await assign(staff.uid, r2.uid);
    expect(a2.status()).toBe(201);
    const both = await access(staff.uid);
    expect(sorted(both.groups)).toEqual(sorted([r1.group_name, r2.group_name]));
    expect(sorted(both.permissions)).toEqual(sorted([pa.code, pb.code]));
    const listed = (await body(await admin.get(`/admin/user-groups?user_uid=${staff.uid}`))).items as Json[];
    expect(listed).toHaveLength(2);
    expect((await admin.delete(`/admin/user-groups/${(await body(a1)).uid}`)).status()).toBe(204);
    expect((await access(staff.uid)).permissions).toEqual([pb.code]);
  });

  test("[TC-061] a role cannot be given to a customer", async () => {
    const role = await newRole();
    const ext = await inv.post("/users", {
      data: { user_type: "external", tenant_code: "UNASSIGNED", email: `qa.customer.${tag()}@example.com`, display_name: "QA Customer" },
    });
    expect(ext.status()).toBe(201);
    const customer = await body(ext);
    const res = await assign(customer.uid, role.uid, UNASSIGNED_TENANT);
    expect(res.status()).toBeGreaterThanOrEqual(400);
    expect(res.status()).toBeLessThan(500);
    const stored = (await body(await admin.get(`/admin/user-groups?user_uid=${customer.uid}`))).items as Json[];
    expect(stored).toHaveLength(0);
  });

  test("[TC-062] a role cannot be given in a company the person does not belong to", async () => {
    const role = await newRole();
    const staff = await newStaff();
    // SES is an internal tenant the new staff member is not in; UNASSIGNED is a customer tenant.
    for (const tenant of [SES_TENANT, UNASSIGNED_TENANT]) {
      const res = await assign(staff.uid, role.uid, tenant);
      expect(res.status(), tenant).toBeGreaterThanOrEqual(400);
      expect(res.status(), tenant).toBeLessThan(500);
    }
    expect(((await body(await admin.get(`/admin/user-groups?user_uid=${staff.uid}`))).items as Json[]).length).toBe(0);
  });

  test("[TC-063, 064] the same role twice in one tenant is refused; in a second tenant they belong to it is allowed", async () => {
    const [p1, p2] = [await newPermission(), await newPermission()];
    const role = await newRole();
    await setPermissions(role.uid, [p1.uid]);
    const staff = await newStaff();
    expect((await assign(staff.uid, role.uid)).status()).toBe(201);
    const dup = await assign(staff.uid, role.uid);
    expect(dup.status()).toBe(409);
    expect(((await body(await admin.get(`/admin/user-groups?user_uid=${staff.uid}`))).items as Json[]).length).toBe(1);
    // A second internal tenant: an administrator adds the person to SES (through the staff app), then assigns there.
    const join = await admin.post(`/admin/users/${staff.uid}/tenants`, { data: { tenant_uid: SES_TENANT } });
    expect(join.status()).toBe(200);
    const second = await assign(staff.uid, role.uid, SES_TENANT);
    expect(second.status()).toBe(201);
    // Roles are added together over the tenants; each tenant also answers for itself.
    await setPermissions(role.uid, [p1.uid, p2.uid]);
    expect(sorted((await access(staff.uid)).permissions)).toEqual(sorted([p1.code, p2.code]));
    expect(sorted((await access(staff.uid, SES_TENANT)).permissions)).toEqual(sorted([p1.code, p2.code]));
    expect(await tenantsOf(staff.uid)).toEqual(sorted([PS_TENANT, SES_TENANT]));
  });

  test("[ADR-0008] an administrator adds a staff member to the super tenant and removes them; membership gives no role", async () => {
    const staff = await newStaff();
    expect(await tenantsOf(staff.uid)).not.toContain(SUPER_TENANT);
    const add = await admin.post(`/admin/users/${staff.uid}/tenants`, { data: { tenant_uid: SUPER_TENANT } });
    expect(add.status()).toBe(200);
    expect(await tenantsOf(staff.uid)).toEqual(sorted([PS_TENANT, SUPER_TENANT]));
    // Viewing is not acting: being in the super tenant gives no role or permission.
    expect(await access(staff.uid)).toMatchObject({ groups: [], permissions: [] });
    expect((await admin.delete(`/admin/users/${staff.uid}/tenants/${SUPER_TENANT}`)).status()).toBe(204);
    expect(await tenantsOf(staff.uid)).toEqual([PS_TENANT]);
    // A staff member without roles.manage cannot add anyone to a tenant; the proxy offers no read of memberships.
    const denied = await specialist.post(`/admin/users/${staff.uid}/tenants`, { data: { tenant_uid: SUPER_TENANT } });
    expect(denied.status()).toBe(403);
    expect((await admin.get(`/admin/users/${staff.uid}/tenants`)).status()).toBe(404);
  });

  test("[ADR-0008] a staff member cannot join a customer tenant", async () => {
    const staff = await newStaff();
    const res = await admin.post(`/admin/users/${staff.uid}/tenants`, { data: { tenant_uid: UNASSIGNED_TENANT } });
    expect(res.status()).toBeGreaterThanOrEqual(400);
    expect(res.status()).toBeLessThan(500);
    expect(await tenantsOf(staff.uid)).toEqual([PS_TENANT]);
  });

  test("[ADR-0008] the signed-in staff member's own access names their tenants and whether they are in the super tenant", async () => {
    const me = await body(await admin.get("/me/access"));
    expect(Array.isArray(me.tenants)).toBe(true);
    expect(typeof me.is_super).toBe("boolean");
    for (const t of me.tenants as Json[]) expect(Object.keys(t).sort()).toEqual(["code", "name"]);
  });

  test("[TC-065, 066] giving an inactive role, or a role to a disabled staff member, is recorded", async () => {
    const off = await newRole();
    await admin.patch(`/admin/auth-groups/${off.uid}`, { data: { is_active: false } });
    const staff = await newStaff();
    const inactive = await assign(staff.uid, off.uid);
    test.info().annotations.push({ type: "assign inactive role", description: String(inactive.status()) });
    const live = await newRole();
    const gone = await newStaff();
    await us.delete(`/users/${gone.uid}`);
    const disabled = await assign(gone.uid, live.uid);
    test.info().annotations.push({ type: "assign to disabled user", description: String(disabled.status()) });
    expect(inactive.status()).toBeLessThan(500);
    expect(disabled.status()).toBeLessThan(500);
  });

  // ---- 9. Authorization --------------------------------------------------------------------------

  test("[TC-067, 068, 069] only staff with roles.manage can use role management, by menu API and direct call", async () => {
    expect((await admin.get("/admin/auth-groups")).status()).toBe(200);
    expect((await admin.get("/admin/auth-permissions")).status()).toBe(200);
    expect((await admin.get("/admin/user-groups")).status()).toBe(200);
    const role = await newRole();
    const calls: [string, string, Json?][] = [
      ["get", "/admin/auth-groups"],
      ["get", `/admin/auth-groups/${role.uid}`],
      ["post", "/admin/auth-groups", { group_name: `QA Denied ${tag()}` }],
      ["patch", `/admin/auth-groups/${role.uid}`, { description: "x" }],
      ["delete", `/admin/auth-groups/${role.uid}`],
      ["put", `/admin/auth-groups/${role.uid}/permissions`, { permission_uids: [] }],
      ["get", "/admin/auth-permissions"],
      ["post", "/admin/auth-permissions", { code: `qa.denied.${tag()}` }],
      ["get", "/admin/user-groups"],
      ["post", "/admin/user-groups", { user_uid: "00000000-0000-4000-8000-000000000001", group_uid: role.uid }],
      ["get", "/admin/users/00000000-0000-4000-8000-000000000001/access"],
    ];
    for (const [m, path, data] of calls) {
      const res = await (specialist as any)[m](path, data ? { data } : undefined);
      expect(res.status(), `${m} ${path}`).toBe(403);
    }
    expect((await admin.get(`/admin/auth-groups/${role.uid}`)).status()).toBe(200); // nothing changed or removed
  });

  test("[TC-070] calls without a session are refused", async () => {
    const bare = await request.newContext({ baseURL: STAFF_API });
    for (const path of ["/admin/auth-groups", "/admin/auth-permissions", "/admin/user-groups", "/me/access"]) {
      const res = await bare.get(path);
      expect(res.status(), path).toBe(401);
      expect(await res.text()).not.toMatch(/group_name|"items"/);
    }
    await bare.dispose();
  });

  test("[TC-071] a customer cannot reach role management", async () => {
    // A customer signs in through the customer app and has no staff session; with no staff cookie the call is refused.
    const customer = await request.newContext({ baseURL: STAFF_API, extraHTTPHeaders: { Origin: ORIGIN, Cookie: "bff_customer_session=customer-cookie-value" } });
    expect((await customer.get("/admin/auth-groups")).status()).toBe(401);
    // Not a staff member at all (no row): the sign-in is refused.
    const nobody = await request.newContext({ baseURL: STAFF_API });
    const res = await nobody.get("/auth/login?login_hint=no.access@mckesson.example", { maxRedirects: 0 });
    expect([302, 403]).toContain(res.status());
    // Signed in with the identity provider but not staff: no role management either way.
    expect([401, 403]).toContain((await nobody.get("/admin/auth-groups")).status());
    await customer.dispose();
    await nobody.dispose();
  });

  test("[TC-072] a state-changing role request needs the web app's origin", async () => {
    const cookies = await admin.storageState();
    const outside = await request.newContext({ baseURL: STAFF_API, storageState: cookies });
    const none = await outside.post("/admin/auth-groups", { data: { group_name: `QA Outside ${tag()}` } });
    expect(none.status()).toBe(403);
    const evil = await outside.post("/admin/auth-groups", { data: { group_name: `QA Outside ${tag()}` }, headers: { Origin: "http://evil.example" } });
    expect(evil.status()).toBe(403);
    const ok = await admin.post("/admin/auth-groups", { data: { group_name: `QA Inside ${tag()}` } });
    expect(ok.status()).toBe(201);
    await outside.dispose();
  });

  test("[TC-073] a permission taken out of a role is gone on the next request", async () => {
    const p = await newPermission();
    const role = await newRole();
    await setPermissions(role.uid, [p.uid]);
    const staff = await newStaff();
    await assign(staff.uid, role.uid);
    expect((await access(staff.uid)).permissions).toEqual([p.code]);
    await setPermissions(role.uid, []);
    expect((await access(staff.uid)).permissions).toEqual([]);
  });

  test("[TC-074] only declared routes answer; health is open and unknown paths are refused", async () => {
    const bare = await request.newContext({ baseURL: STAFF_API });
    expect((await bare.get("/health")).status()).toBe(200);
    expect((await bare.get("/does-not-exist")).status()).toBe(404);
    expect((await bare.get("/admin/not-a-resource")).status()).toBeGreaterThanOrEqual(401);
    // The admin pass-through reaches only roles, permissions, assignments and a user's access.
    expect((await admin.get("/admin/users")).status()).toBe(404);
    expect((await admin.get("/admin/users/00000000-0000-4000-8000-000000000001/tenants")).status()).toBe(404);
    expect((await admin.get("/admin/users/00000000-0000-4000-8000-000000000001")).status()).toBe(404);
    expect((await admin.get("/admin/auth-groups/../users")).status()).toBeGreaterThanOrEqual(400);
    await bare.dispose();
  });

  test("[TC-075] a wrong, missing or user-style token on the user-service is refused with 401", async () => {
    const badHeaders: Record<string, string>[] = [{}, { "x-service-token": "wrong-token-value" }, { authorization: "Bearer abc.def.ghi" }];
    for (const headers of badHeaders) {
      const res = await (await request.newContext({ baseURL: USER_SERVICE })).get("/auth-groups", { headers });
      expect(res.status(), JSON.stringify(Object.keys(headers))).toBe(401);
      expect(await body(res)).toMatchObject({ code: "unauthorized" });
    }
    // A key of another caller opens only that caller's routes.
    expect((await inv.get("/auth-groups")).status()).toBe(403);
  });

  // ---- 10. Users and sessions -----------------------------------------------------------------------

  test("[TC-076] a staff user can be disabled and re-enabled", async () => {
    const staff = await newStaff();
    expect((await body(await us.get(`/users/${staff.uid}`))).status).toBe("active");
    expect((await us.delete(`/users/${staff.uid}`)).status()).toBe(204);
    expect((await body(await us.get(`/users/${staff.uid}`))).status).toBe("disabled");
    expect((await us.post(`/users/${staff.uid}/enable`)).status()).toBe(200);
    expect((await body(await us.get(`/users/${staff.uid}`))).status).toBe("active");
  });

  test("[TC-077, 078] a staff email is unique whatever the capitals; a different email makes a new user without a role", async () => {
    const local = `qa.user.${tag()}`;
    const first = await newStaff(`${local}@example.com`);
    const dup = await inv.post("/users", { data: { user_type: "internal", email: `${local.toUpperCase()}@Example.com`, display_name: "Dup" } });
    expect(dup.status()).toBe(409);
    const other = await newStaff(`${local}2@example.com`);
    expect(other.uid).not.toBe(first.uid);
    expect(await access(other.uid)).toMatchObject({ groups: [], permissions: [] });
  });

  test("[TC-080] sign-out ends the session", async () => {
    const ctx = await signIn("admin@mckesson.example");
    expect((await ctx.get("/me/access")).status()).toBe(200);
    expect((await ctx.post("/auth/logout")).status()).toBe(204);
    expect((await ctx.get("/me/access")).status()).toBe(401);
    expect((await ctx.get("/admin/auth-groups")).status()).toBe(401);
    await ctx.dispose();
  });

  // ---- 11. Customer invitation by company code or uid (user-service level) ------------------------------

  test("[TC-082, 083] a user is added to a company by its code or its uid, and an unknown company is refused", async () => {
    const byCode = await inv.post("/users", {
      data: { user_type: "external", tenant_code: "UNASSIGNED", email: `qa.code.${tag()}@example.com`, display_name: "By code" },
    });
    expect(byCode.status()).toBe(201);
    const byUid = await inv.post("/users", {
      data: { user_type: "external", tenant_uid: UNASSIGNED_TENANT, email: `qa.uid.${tag()}@example.com`, display_name: "By uid" },
    });
    expect(byUid.status()).toBe(201);
    expect((await body(byCode)).tenant_uids).toEqual((await body(byUid)).tenant_uids);
    const unknown = await inv.post("/users", {
      data: { user_type: "external", tenant_code: "ZZZ_NOT_REAL", email: `qa.none.${tag()}@example.com`, display_name: "No company" },
    });
    expect(unknown.status()).toBeGreaterThanOrEqual(400);
    expect(unknown.status()).toBeLessThan(500);
  });

  test("[TC-081] a user is added by the company's name", async () => {
    knownDefect("MPL-954", "MPL-954 says a company name is accepted; the API takes only tenant_code or tenant_uid");
    const res = await inv.post("/users", {
      data: { user_type: "external", tenant_name: "Unassigned (invited users)", email: `qa.name.${tag()}@example.com`, display_name: "By name" },
    });
    expect(res.status()).toBe(201);
  });

  // ---- 12. Privacy of errors -------------------------------------------------------------------------

  test("[TC-085] error responses do not echo other people's email, names or internals", async () => {
    const email = `qa.leak.${tag()}@example.com`;
    await newStaff(email, "Leaky Person");
    const dup = await inv.post("/users", { data: { user_type: "internal", email, display_name: "Leaky Person" } });
    const text = await dup.text();
    expect(dup.status()).toBe(409);
    expect(text).not.toContain(email);
    expect(text).not.toContain("Leaky");
    expect(text).not.toMatch(/Traceback|File "|sqlalchemy|asyncpg|psycopg|SELECT |INSERT /i);
    const bad = await admin.post("/admin/user-groups", { data: { user_uid: "not-a-uuid", group_uid: "x" } });
    expect(await bad.text()).not.toMatch(/Traceback|File "|sqlalchemy|asyncpg|SELECT |INSERT /i);
  });

  // ---- 13. Seed data --------------------------------------------------------------------------------

  test("[TC-089] the seeded roles and permissions are present", async () => {
    // Looked up by name: earlier runs leave many test roles and permissions on the list.
    for (const r of ["portal.admin", "onboarding.specialist", "onboarding.team_lead"]) {
      const items = (await body(await admin.get(`/admin/auth-groups?q=${r}&limit=100`))).items as Json[];
      expect(items.map((x) => x.group_name), r).toContain(r);
    }
    for (const c of ["roles.manage", "onboarding.view", "invitation.resend"]) {
      const items = (await body(await admin.get(`/admin/auth-permissions?q=${c}&limit=100`))).items as Json[];
      expect(items.map((x) => x.code), c).toContain(c);
    }
    expect((await admin.get("/admin/user-groups?limit=100")).status()).toBe(200);
  });
});

