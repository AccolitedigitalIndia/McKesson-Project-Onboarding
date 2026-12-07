import { describe, expect, it } from "vitest";
import { API_PATHS } from "../api";

describe("okta_js recovery paths", () => {
  it("defines start and finish under /auth/recovery/okta", () => {
    expect(API_PATHS.recoveryOktaStart).toBe("/auth/recovery/okta/start");
    expect(API_PATHS.recoveryOktaFinish).toBe("/auth/recovery/okta/finish");
  });
});
