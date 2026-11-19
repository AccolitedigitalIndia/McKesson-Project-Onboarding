import { describe, expect, it } from "vitest";
import { resolveSignInUrl } from "./signInUrl";

describe("resolveSignInUrl", () => {
  it("uses the configured URL", () => {
    expect(
      resolveSignInUrl({ VITE_SIGNIN_URL: " https://onboard.example/login ", DEV: false }),
    ).toBe("https://onboard.example/login");
  });

  it("falls back to the local customer app in dev", () => {
    expect(resolveSignInUrl({ DEV: true })).toBe("http://localhost:5173/login");
  });

  it("is not configured outside dev without a URL", () => {
    expect(resolveSignInUrl({ DEV: false })).toBeNull();
    expect(resolveSignInUrl({ VITE_SIGNIN_URL: "  ", DEV: false })).toBeNull();
  });
});
