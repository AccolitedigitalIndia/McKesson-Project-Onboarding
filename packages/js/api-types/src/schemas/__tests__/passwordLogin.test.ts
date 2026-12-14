import { describe, expect, it } from "vitest";
import { supportReferenceOf } from "../errors";
import {
  MIN_PASSWORD_LENGTH,
  PasswordStatusResponseSchema,
  PasswordUserImportErrorsSchema,
  PasswordUserImportResultSchema,
} from "../passwordLogin";

describe("PasswordStatusResponseSchema", () => {
  it("parses the server answer", () => {
    expect(
      PasswordStatusResponseSchema.parse({
        exists: true,
        password_set: false,
        questions: ["a", "b"],
      }),
    ).toEqual({ exists: true, password_set: false, questions: ["a", "b"] });
    expect(
      PasswordStatusResponseSchema.safeParse({
        exists: false,
        password_set: false,
        questions: null,
      }).success,
    ).toBe(true);
  });

  it("refuses a renamed or wrong-typed field", () => {
    expect(
      PasswordStatusResponseSchema.safeParse({ exists: true, passwordSet: true, questions: null })
        .success,
    ).toBe(false);
    expect(
      PasswordStatusResponseSchema.safeParse({ exists: true, password_set: true, questions: ["a"] })
        .success,
    ).toBe(false);
  });
});

describe("password user import schemas", () => {
  it("parses a result and a list of problems", () => {
    expect(
      PasswordUserImportResultSchema.safeParse({
        created: 1,
        exists: 0,
        rows: [{ line: 2, status: "created" }],
      }).success,
    ).toBe(true);
    expect(
      PasswordUserImportErrorsSchema.safeParse({ errors: [{ line: 2, column: "", message: "x" }] })
        .success,
    ).toBe(true);
  });

  it("refuses an unknown row status and a missing column", () => {
    expect(
      PasswordUserImportResultSchema.safeParse({
        created: 1,
        exists: 0,
        rows: [{ line: 2, status: "weird" }],
      }).success,
    ).toBe(false);
    expect(
      PasswordUserImportErrorsSchema.safeParse({ errors: [{ line: 2, message: "x" }] }).success,
    ).toBe(false);
  });
});

describe("supportReferenceOf", () => {
  it("reads the envelope first, then a top-level reference", () => {
    expect(
      supportReferenceOf({
        error: { code: "c", message: "m", reference: "7f3c-ab12" },
        reference: "X-Y-1",
      }),
    ).toBe("7f3c-ab12");
    expect(supportReferenceOf({ reference: "MCK-AUTH-12345" })).toBe("MCK-AUTH-12345");
    expect(supportReferenceOf({ reference: "ab-12-cd-34567" })).toBe("ab-12-cd-34567");
  });

  it("drops anything that is not a plain token", () => {
    expect(supportReferenceOf({ reference: "<img src=x onerror=alert(1)>" })).toBeUndefined();
    expect(supportReferenceOf(null)).toBeUndefined();
    expect(supportReferenceOf({ error: { reference: 5 } })).toBeUndefined();
  });
});

it("keeps the minimum length the server enforces", () => {
  expect(MIN_PASSWORD_LENGTH).toBe(12);
});
