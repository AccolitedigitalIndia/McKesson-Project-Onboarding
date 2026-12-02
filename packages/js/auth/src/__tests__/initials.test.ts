import { describe, expect, it } from "vitest";
import { getInitials } from "../initials";

describe("getInitials", () => {
  it("uses first and last word of the name", () => {
    expect(getInitials({ name: "Amit Patel" })).toBe("AP");
    expect(getInitials({ name: "Mary Jane Watson" })).toBe("MW");
    expect(getInitials({ name: "madonna" })).toBe("M");
  });
  it("falls back to the email local part", () => {
    expect(getInitials({ email: "amit.patel@example.com" })).toBe("AP");
    expect(getInitials({ email: "demo@example.com" })).toBe("D");
  });
  it("prefers name over email", () => {
    expect(getInitials({ name: "Amit Patel", email: "zz@example.com" })).toBe("AP");
  });
  it("returns ? when there is nothing to go on", () => {
    expect(getInitials(null)).toBe("?");
    expect(getInitials({})).toBe("?");
  });
});
