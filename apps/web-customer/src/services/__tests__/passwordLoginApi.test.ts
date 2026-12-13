import { afterEach, describe, expect, it, vi } from "vitest";
import { postPasswordLogin, postChoosePassword, postPasswordStatus } from "../passwordLoginApi";

// The call to the dev/QA-only password route, with fetch replaced. The browser must never show
// server text: only a well-formed support reference and the "role being set up" answer are kept.
const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();

afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

function answer(status: number, body?: unknown) {
  vi.stubGlobal("fetch", fetchMock);
  fetchMock.mockResolvedValue(
    new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
}

describe("postPasswordLogin", () => {
  it("posts JSON to the same-origin route with cookies on", async () => {
    answer(204);

    expect(await postPasswordLogin("a@example.com", "secret password")).toEqual({ ok: true });

    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/auth/password/login");
    expect(init?.method).toBe("POST");
    expect(init?.credentials).toBe("include");
    expect(JSON.parse(String(init?.body))).toEqual({
      email: "a@example.com",
      password: "secret password",
    });
  });

  it("keeps a well-formed reference of a refusal", async () => {
    answer(401, { detail: "Invalid email or password", reference: "MCK-AUTH-12345" });

    expect(await postPasswordLogin("a@example.com", "x")).toEqual({
      ok: false,
      status: 401,
      reference: "MCK-AUTH-12345",
      rolePending: false,
    });
  });

  it("reads the reference of the standard error envelope, with digits and hyphens in it", async () => {
    answer(500, { error: { code: "internal_error", message: "m", reference: "4f2a-91c0-ab" } });
    expect(await postPasswordLogin("a@example.com", "x")).toMatchObject({
      status: 500,
      reference: "4f2a-91c0-ab",
    });

    answer(401, { detail: "x", reference: "MCK2-AUTH-12345" });
    expect(await postPasswordLogin("a@example.com", "x")).toMatchObject({
      reference: "MCK2-AUTH-12345",
    });
  });

  it("drops a reference that is not in the support-reference format", async () => {
    answer(401, { reference: "<img src=x onerror=alert(1)>" });

    const result = await postPasswordLogin("a@example.com", "x");

    expect(result).toMatchObject({ ok: false, status: 401, reference: undefined });
  });

  it("knows the role-being-set-up answer, and only that exact one", async () => {
    answer(403, { detail: "role_pending" });
    expect(await postPasswordLogin("a@example.com", "x")).toMatchObject({ rolePending: true });

    answer(403, { detail: "Origin not allowed" });
    expect(await postPasswordLogin("a@example.com", "x")).toMatchObject({
      status: 403,
      rolePending: false,
    });
  });

  it("knows role_pending only on a 403", async () => {
    answer(401, { detail: "role_pending" });

    expect(await postPasswordLogin("a@example.com", "x")).toMatchObject({ rolePending: false });
  });

  it("copes with an error that has no JSON body", async () => {
    answer(502);

    expect(await postPasswordLogin("a@example.com", "x")).toEqual({
      ok: false,
      status: 502,
      reference: undefined,
      rolePending: false,
    });
  });
});

describe("postPasswordStatus", () => {
  it("posts only the email and reads whether a password is set and the two questions", async () => {
    answer(200, { exists: true, password_set: false, questions: ["First pet?", "First city?"] });

    expect(await postPasswordStatus("a@example.com")).toEqual({
      exists: true,
      passwordSet: false,
      questions: ["First pet?", "First city?"],
    });
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/auth/password/status");
    expect(init?.credentials).toBe("include");
    expect(JSON.parse(String(init?.body))).toEqual({ email: "a@example.com" });
  });

  it("reads a set password and has no questions when the list is null", async () => {
    answer(200, { exists: true, password_set: true, questions: null });

    expect(await postPasswordStatus("a@example.com")).toEqual({
      exists: true,
      passwordSet: true,
      questions: ["", ""],
    });
  });

  it("treats a renamed or mistyped field as a failure, never as 'no password yet'", async () => {
    answer(200, { exists: true, passwordSet: true, questions: null }); // password_set renamed
    await expect(postPasswordStatus("a@example.com")).rejects.toThrow();

    answer(200, { exists: true, password_set: false, questions: ["only one"] });
    await expect(postPasswordStatus("a@example.com")).rejects.toThrow();

    answer(200, "not an object");
    await expect(postPasswordStatus("a@example.com")).rejects.toThrow();
  });

  it("reads an unknown address as not existing", async () => {
    answer(200, { exists: false, password_set: false, questions: null });

    expect(await postPasswordStatus("nobody@example.com")).toMatchObject({ exists: false });
  });

  it("is null only for 404 (the sign-in is not enabled here)", async () => {
    answer(404, { detail: "Not found" });

    expect(await postPasswordStatus("a@example.com")).toBeNull();
  });

  it.each([429, 500, 502, 403])("throws for a %i, which is not 'not available'", async (status) => {
    answer(status, { detail: "x" });

    await expect(postPasswordStatus("a@example.com")).rejects.toThrow();
  });
});

describe("postChoosePassword", () => {
  const input = {
    email: "a@example.com",
    dob: "1990-04-02",
    answer1: "Rex",
    answer2: "Lisbon",
    password: "a brand new password",
  };

  it("posts the details with the field names the server expects", async () => {
    answer(204);

    expect(await postChoosePassword(input)).toEqual({ ok: true });
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/auth/password/set-password");
    expect(JSON.parse(String(init?.body))).toEqual({
      email: "a@example.com",
      dob: "1990-04-02",
      answer_1: "Rex",
      answer_2: "Lisbon",
      password: "a brand new password",
    });
  });

  it("keeps a well-formed reference of a refusal and drops anything else", async () => {
    answer(401, { detail: "The details do not match", reference: "MCK-AUTH-12345" });
    expect(await postChoosePassword(input)).toEqual({
      ok: false,
      status: 401,
      reference: "MCK-AUTH-12345",
      passwordRules: false,
    });

    answer(401, { reference: "<script>alert(1)</script>" });
    expect((await postChoosePassword(input)) as { reference?: string }).toMatchObject({
      reference: undefined,
    });
  });

  it("tells a password-rule refusal (422) apart", async () => {
    answer(422, { detail: "password_rules", message: "server text that is never shown" });

    expect(await postChoosePassword(input)).toMatchObject({ ok: false, passwordRules: true });
  });

  it("keeps the envelope reference of a 5xx and does not call it a password rule", async () => {
    answer(500, { error: { code: "internal_error", message: "m", reference: "ab12-cd34" } });

    expect(await postChoosePassword(input)).toEqual({
      ok: false,
      status: 500,
      reference: "ab12-cd34",
      passwordRules: false,
    });
  });
});
