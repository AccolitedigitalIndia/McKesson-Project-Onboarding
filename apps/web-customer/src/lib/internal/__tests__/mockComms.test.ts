import { afterEach, describe, expect, it } from "vitest";
import { __resetCommsForTests, appendNote, listComms, type CommEntry } from "../mockComms";

afterEach(() => {
  __resetCommsForTests();
});

describe("mockComms", () => {
  it("returns seeded entries newest-first for a known customer", () => {
    const entries = listComms("cust-patel-ophthalmology");
    expect(entries.length).toBeGreaterThan(0);
    const sortedDescending = [...entries].sort((a, b) => b.sentAt.localeCompare(a.sentAt));
    expect(entries).toEqual(sortedDescending);
  });

  it("returns an empty array for an unknown customer", () => {
    expect(listComms("cust-does-not-exist")).toEqual([]);
  });

  it("appendNote prepends a new mckesson note that listComms returns first", () => {
    const before = listComms("cust-patel-ophthalmology");
    const created = appendNote("cust-patel-ophthalmology", "QA spot check", "Test User");

    expect(created).toMatchObject<Partial<CommEntry>>({
      customerId: "cust-patel-ophthalmology",
      author: "Test User",
      role: "mckesson",
      channel: "note",
      body: "QA spot check",
    });
    const after = listComms("cust-patel-ophthalmology");
    expect(after).toHaveLength(before.length + 1);
    expect(after[0]).toEqual(created);
  });

  it("isolates notes by customerId", () => {
    appendNote("cust-patel-ophthalmology", "patel-only", "Test User");
    expect(listComms("cust-midwest-health-alliance").some((e) => e.body === "patel-only")).toBe(
      false,
    );
  });
});
