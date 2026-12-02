import { describe, expect, it, vi } from "vitest";

vi.mock("../../../lib/auth/bff", () => ({ bffAuthProvider: {} }));

import { safeRedirectPath } from "../useSignin";

describe("safeRedirectPath", () => {
  it.each(["/", "/onboarding/welcome", "/internal/dashboard?tab=1"])(
    "keeps in-app path %s",
    (p) => {
      expect(safeRedirectPath(p)).toBe(p);
    },
  );

  it.each([
    "//evil.example",
    "/\\evil.example",
    "https://evil.example",
    "javascript:alert(1)",
    "/x:y",
    "",
    null,
    undefined,
  ])("falls back to / for %s", (p) => {
    expect(safeRedirectPath(p)).toBe("/");
  });
});
