import { describe, expect, it } from "vitest";
import { checkCustomerAppUrl } from "../config";

// VITE_CUSTOMER_APP_URL rules. Production builds (Docker images, the local kind
// cluster) need https, except plain http on a loopback host.
describe("checkCustomerAppUrl", () => {
  const prod = { production: true, staffOrigin: "https://staff.example.com" };

  it("returns the origin of an https customer app", () => {
    expect(checkCustomerAppUrl("https://onboard.example.com/some/path", prod)).toBe(
      "https://onboard.example.com",
    );
  });

  it("accepts plain http on localhost in a production build (local cluster)", () => {
    expect(checkCustomerAppUrl("http://localhost:5173", prod)).toBe("http://localhost:5173");
    expect(checkCustomerAppUrl("http://127.0.0.1:5173", prod)).toBe("http://127.0.0.1:5173");
  });

  it("rejects plain http on any other host in a production build", () => {
    expect(() => checkCustomerAppUrl("http://onboard.example.com", prod)).toThrow("must use https");
  });

  it("allows plain http anywhere in dev", () => {
    expect(checkCustomerAppUrl("http://onboard.test:5173", { production: false })).toBe(
      "http://onboard.test:5173",
    );
  });

  it("rejects a relative URL and the staff app's own origin", () => {
    expect(() => checkCustomerAppUrl("/login", prod)).toThrow("absolute URL");
    expect(() => checkCustomerAppUrl("https://staff.example.com", prod)).toThrow(
      "not the staff app",
    );
  });
});
