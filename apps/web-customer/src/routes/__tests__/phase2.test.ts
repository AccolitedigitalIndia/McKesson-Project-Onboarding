import { describe, expect, it, vi } from "vitest";

vi.mock("../../lib/auth", () => ({ authProvider: { isAuthenticated: () => false } }));
vi.mock("../../lib/auth/bff", () => ({ bffAuthProvider: {} }));

import { firstName } from "../home";
import { staffSigninTarget } from "../login/redirecting";

describe("firstName (3.13 greeting)", () => {
  it.each([
    ["Dr. Amit Patel", "Amit"],
    ["Jane Doe", "Jane"],
    ["Prof Ada Lovelace", "Ada"],
    ["", ""],
    [undefined, ""],
  ])("%s -> %s", (input, expected) => {
    expect(firstName(input)).toBe(expected);
  });
});

const STAFF = "https://staff.example";

describe("staffSigninTarget (1.1 hand-off)", () => {
  it("follows a URL on the configured staff origin", () => {
    expect(
      staffSigninTarget(
        { step: "staff", redirectTo: "https://staff.example/auth/login?login_hint=a" },
        STAFF,
      ),
    ).toBe("https://staff.example/auth/login?login_hint=a");
  });

  it("refuses another origin, even over https", () => {
    expect(
      staffSigninTarget({ step: "staff", redirectTo: "https://evil.example/auth/login" }, STAFF),
    ).toBeNull();
  });

  it("allows http only for a localhost staff app", () => {
    expect(
      staffSigninTarget(
        { step: "staff", redirectTo: "http://localhost:5174/auth/login" },
        "http://localhost:5174",
      ),
    ).toBe("http://localhost:5174/auth/login");
    expect(
      staffSigninTarget(
        { step: "staff", redirectTo: "http://staff.example/x" },
        "http://staff.example",
      ),
    ).toBeNull();
  });

  it.each([
    { step: "staff" as const, redirectTo: "javascript:alert(1)" },
    { step: "staff" as const, redirectTo: "/relative" },
    { step: "staff" as const, redirectTo: null },
    { step: "password" as const, redirectTo: "https://staff.example" },
    undefined,
  ])("refuses %j", (input) => {
    expect(staffSigninTarget(input, STAFF)).toBeNull();
  });
});
