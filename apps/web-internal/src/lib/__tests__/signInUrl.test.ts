import { describe, expect, it } from "vitest";
import { resolveSignInUrl } from "../signInUrl";

describe("resolveSignInUrl", () => {
  it("uses the configured URL", () => {
    expect(
      resolveSignInUrl({ VITE_SIGNIN_URL: " https://onboard.example/login ", DEV: false }),
    ).toBe("https://onboard.example/login");
  });

  it("is not configured without a URL, in dev or anywhere else", () => {
    expect(resolveSignInUrl({ DEV: true })).toBeNull();
    expect(resolveSignInUrl({ DEV: false })).toBeNull();
    expect(resolveSignInUrl({ VITE_SIGNIN_URL: "  ", DEV: false })).toBeNull();
  });
});
