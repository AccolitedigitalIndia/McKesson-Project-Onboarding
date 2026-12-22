/**
 * Command Center Case Details: the Zod enums must match the StrEnums in onboard-schemas
 * (packages/python/mckesson-onboard-shared-api/src/shared_api/schemas.py), value for value, in order, and every
 * state must have a label.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import * as caseDetail from "../caseDetail.js";
import {
  CUSTOMER_ACCESS_LABELS,
  CustomerAccessStateEnum,
  HANDOFF_STATUS_LABELS,
  HandoffStatusEnum,
} from "../index.js";

// Every enum and every object schema the file exports, by the name of its Python twin
// (`FooEnum` is `class Foo(StrEnum)`, `FooSchema` is `class Foo(BaseModel)`), so a new one is
// compared without being listed here.
const exported = Object.entries(caseDetail as Record<string, unknown>);
const enums = exported.flatMap(([name, value]) => {
  const options = (value as { options?: unknown } | null)?.options;
  return name.endsWith("Enum") && Array.isArray(options)
    ? [[name.slice(0, -"Enum".length), options as string[]] as const]
    : [];
});
const models = exported.flatMap(([name, value]) => {
  const shape = (value as { shape?: unknown } | null)?.shape;
  return name.endsWith("Schema") && shape && typeof shape === "object"
    ? [[name.slice(0, -"Schema".length), Object.keys(shape)] as const]
    : [];
});

const source = readFileSync(
  join(
    import.meta.dirname,
    "../../../../../python/mckesson-onboard-shared-api/src/shared_api/schemas.py",
  ),
  "utf-8",
);

function pythonEnum(name: string): string[] {
  const from = source.indexOf(`class ${name}(StrEnum):`);
  if (from < 0) throw new Error(`${name} not found in schemas.py`);
  const end = source.indexOf("\n\n\n", from);
  const block = source.slice(from, end < 0 ? undefined : end);
  return [...block.matchAll(/^\s{4}\w+ = "([a-z_]+)"/gm)].map((m) => m[1] ?? "");
}

/** The field names of a Pydantic model, as the API sends them (camelCase). */
function pythonFields(name: string): string[] {
  const from = source.indexOf(`class ${name}(BaseModel):`);
  if (from < 0) throw new Error(`${name} not found in schemas.py`);
  const end = source.indexOf("\n\n\n", from);
  const block = source.slice(from, end < 0 ? undefined : end);
  return [...block.matchAll(/^\s{4}([a-z_]+): /gm)]
    .map((m) => m[1] ?? "")
    .filter((f) => f !== "model_config")
    .map((f) => f.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase()));
}

describe("case detail enums match Python", () => {
  it("finds the enums", () => {
    expect(enums.length).toBeGreaterThanOrEqual(9);
  });

  it.each(enums)("%s", (name, options) => {
    expect(options).toEqual(pythonEnum(name));
  });

  it("labels every state", () => {
    expect(Object.keys(HANDOFF_STATUS_LABELS)).toEqual(HandoffStatusEnum.options);
    expect(Object.keys(CUSTOMER_ACCESS_LABELS)).toEqual(CustomerAccessStateEnum.options);
  });
});

describe("case detail models have the fields of the Python models", () => {
  it("finds the models", () => {
    expect(models.length).toBeGreaterThanOrEqual(22);
  });

  it.each(models)("%s", (name, fields) => {
    expect([...fields].sort()).toEqual(pythonFields(name).sort());
  });
});
