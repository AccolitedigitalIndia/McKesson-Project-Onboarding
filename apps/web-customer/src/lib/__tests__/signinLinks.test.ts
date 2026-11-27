// Author: Mehzabeen Malik

import { afterEach, describe, expect, it, vi } from "vitest";
import { externalLegalDocuments, legalLink } from "../signinLinks";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("legalLink", () => {
  it("goes to the portal's page for each document brought in", () => {
    expect(legalLink("terms-of-use")).toEqual({ to: "/legal/terms-of-use" });
    expect(legalLink("do-not-sell")).toEqual({ to: "/legal/do-not-sell" });
  });

  it("keeps the Privacy Notice on McKesson's site by default", () => {
    expect(legalLink("privacy-notice")).toEqual({
      href: "https://www.mckesson.com/utility/privacy-notice/",
    });
  });

  it("brings documents in, or sends them out, by configuration", () => {
    vi.stubEnv("VITE_LEGAL_EXTERNAL_DOCUMENTS", "none");
    expect(legalLink("privacy-notice")).toEqual({ to: "/legal/privacy-notice" });
    vi.stubEnv("VITE_LEGAL_EXTERNAL_DOCUMENTS", " Terms-of-Use , nonsense");
    expect([...externalLegalDocuments()]).toEqual(["terms-of-use"]);
    expect(legalLink("terms-of-use")).toEqual({
      href: "https://www.mckesson.com/utility/terms-of-use/",
    });
  });
});
