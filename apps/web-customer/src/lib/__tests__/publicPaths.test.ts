// Author: Mehzabeen Malik

import { describe, expect, it } from "vitest";
import { isPublicPath, monitorsSession } from "../publicPaths";

describe("public paths and session monitoring", () => {
  it.each([
    "/login",
    "/login/password",
    "/activate/login",
    "/forgot-password",
    "/reset-password/new",
    "/auth/callback",
  ])("%s is public and not monitored (no session yet)", (path) => {
    expect(isPublicPath(path)).toBe(true);
    expect(monitorsSession(path)).toBe(false);
  });

  it.each(["/legal/terms-of-use", "/legal/do-not-sell"])(
    "%s is public and still monitored for a signed-in reader",
    (path) => {
      expect(isPublicPath(path)).toBe(true);
      expect(monitorsSession(path)).toBe(true);
    },
  );

  it.each(["/", "/home", "/no-access", "/onboarding/welcome"])(
    "%s needs sign-in and is monitored",
    (path) => {
      expect(isPublicPath(path)).toBe(false);
      expect(monitorsSession(path)).toBe(true);
    },
  );

  it("does not treat look-alike paths as public", () => {
    expect(isPublicPath("/loginx")).toBe(false);
    expect(isPublicPath("/legal")).toBe(false);
  });
});
