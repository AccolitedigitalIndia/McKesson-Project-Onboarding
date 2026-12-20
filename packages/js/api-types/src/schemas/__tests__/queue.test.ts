/**
 * Command Center queue: the Zod enums must match the StrEnums in onboard-schemas
 * (packages/python/mckesson-onboard-shared-api/src/shared_api/schemas.py), value for value, in order.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  CaseActionEnum,
  CaseHealthEnum,
  CaseOutcomeEnum,
  CasePriorityEnum,
  CaseStatusEnum,
  FunctionProgressStateEnum,
  PacketStatusEnum,
  QUEUE_STAFF_ROLES,
  QueueCaseSchema,
  QueueTabEnum,
  WaitingOnPartyEnum,
  WorkFunctionEnum,
} from "../index.js";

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

describe("queue enums match Python", () => {
  it.each([
    ["CaseStatus", CaseStatusEnum.options],
    ["CaseHealth", CaseHealthEnum.options],
    ["CasePriority", CasePriorityEnum.options],
    ["WorkFunction", WorkFunctionEnum.options],
    ["WaitingOnParty", WaitingOnPartyEnum.options],
    ["FunctionProgressState", FunctionProgressStateEnum.options],
    ["PacketStatus", PacketStatusEnum.options],
    ["CaseOutcome", CaseOutcomeEnum.options],
    ["CaseAction", CaseActionEnum.options],
    ["QueueTab", QueueTabEnum.options],
  ])("%s", (name, options) => {
    expect(pythonEnum(name)).toEqual([...options]);
  });

  it("gives every staff role but admin a queue", () => {
    expect(QUEUE_STAFF_ROLES).not.toContain("admin");
    expect(QUEUE_STAFF_ROLES).toHaveLength(6);
  });
});

describe("QueueCaseSchema", () => {
  it("drops actions this app does not know", () => {
    const parsed = QueueCaseSchema.parse({
      id: "c1",
      caseNumber: "OB-1",
      practice: "Patel Ophthalmology",
      specialty: "Ophthalmology",
      priority: "standard",
      estimatedValue: 1,
      salesRep: "Max Manager",
      status: "in_progress",
      health: "on_track",
      goLiveDate: "2026-12-31",
      daysInQueue: 1,
      progress: 50,
      functionProgress: [],
      waitingOn: { party: "mckesson", team: "onboarding", label: "Onboarding" },
      nextAction: { label: "Continue onboarding", ownerLabel: "You", mine: true },
      actions: ["release", "teleport"],
    });
    expect(parsed.actions).toEqual(["release"]);
  });
});
