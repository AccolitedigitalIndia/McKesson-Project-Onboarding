import { describe, expect, it } from "vitest";
import {
  CfgDraftSchema,
  CfgMovedSchema,
  CfgValidationSchema,
  CfgVersionSchema,
  CfgWorkflowListSchema,
  STAFF_ROLES,
  StaffAccessSchema,
  WfTaskSchema,
  WfWorkflowDetailSchema,
  WfWorkflowListSchema,
  canUseWfConsole,
} from "../index.js";

const access = (status: string, roles: string[]) =>
  StaffAccessSchema.parse({ status, roles, name: "A", email: "a@example.com" });

describe("canUseWfConsole", () => {
  it("admits staff who may manage roles and the wf_runner role", () => {
    expect(canUseWfConsole(access("granted", [STAFF_ROLES.admin]))).toBe(true);
    expect(canUseWfConsole(access("granted", ["system.wf_runner"]))).toBe(true);
  });

  it("refuses everyone else, and a person without access whatever the roles say", () => {
    expect(canUseWfConsole(access("granted", ["onboarding.specialist"]))).toBe(false);
    expect(canUseWfConsole(access("no_app_access", [STAFF_ROLES.admin]))).toBe(false);
    expect(canUseWfConsole(access("role_pending", ["system.wf_runner"]))).toBe(false);
  });
});

describe("the console's schemas", () => {
  it("does not hide a changed contract: a wrong type fails instead of taking the default", () => {
    const row = {
      onboarding_id: "o1",
      opportunity_id: "006-1234",
      label: "x",
      status: "in_progress",
      started_at: "2026-01-01T00:00:00Z",
      customer_type: "gpo",
      workflow: "onboarding_v2",
      version_no: 1,
    };
    expect(WfWorkflowListSchema.parse([{ ...row, trashed: true }])[0]?.trashed).toBe(true);
    expect(() => WfWorkflowListSchema.parse([{ ...row, trashed: "yes" }])).toThrow();
  });

  it("reads a workflow list, with the trash flag defaulting to false", () => {
    const [item] = WfWorkflowListSchema.parse([
      {
        onboarding_id: "o1",
        opportunity_id: "006-1234",
        label: "006-1234 (independent_pharmacy)",
        status: "in_progress",
        started_at: "2026-01-01T00:00:00Z",
        customer_type: "independent_pharmacy",
        workflow: "onboarding_v2",
        version_no: 1,
      },
    ]);
    expect(item?.trashed).toBe(false);
  });

  it("fills the optional lists of a detail and a task with empties", () => {
    const detail = WfWorkflowDetailSchema.parse({
      onboarding_id: "o1",
      opportunity_id: "006-1",
      tenant_code: "T",
      status: "in_progress",
      owning_tenant: "PS",
      started_at: "2026-01-01T00:00:00Z",
      customer_type: "x",
      workflow: "w",
      version_no: 1,
      snapshot_sha256: "abc",
      snapshot_ok: true,
      step_instances: [],
      actions_queued: [],
      steps: [],
      facts: {},
      expected_events: [],
    });
    expect(detail.required_documents).toEqual([]);
    expect(detail.scheduled_events).toEqual([]);
    const task = WfTaskSchema.parse({
      task_id: "t1",
      onboarding_id: "o1",
      opportunity_id: "006-1",
      step: "S01",
      title: "Do it",
      status: "open",
      completion_event_type: null,
    });
    expect(task.answer_options).toEqual([]);
    expect(task.simulated).toBe(false);
  });

  it("refuses a payload that is not what the worker sends", () => {
    expect(() => WfWorkflowListSchema.parse([{ onboarding_id: 1 }])).toThrow();
  });
});

describe("the configurator's schemas", () => {
  it("reads the version list and a version, filling what the engine may leave out", () => {
    const [flow] = CfgWorkflowListSchema.parse([
      {
        workflow_id: "w1",
        workflow_key: "onboarding_v2",
        name: "Onboarding",
        scope: null,
        versions: [{ version_id: "v1", version_no: 1, status: "draft", published_at: null }],
      },
    ]);
    expect(flow?.versions[0]?.is_current).toBe(false);

    const version = CfgVersionSchema.parse({
      version_id: "v1",
      workflow_key: "onboarding_v2",
      version_no: 1,
      status: "draft",
      editable: true,
      steps: [
        {
          id: "s1",
          code: "S01",
          name: "ON SVOC",
          who: ["sales"],
          done_when: { fact: "x" },
          enabled: true,
          position: 1,
          documents: null,
        },
      ],
      facts: [],
    });
    expect(version.milestones).toEqual([]);
    expect(version.steps[0]?.dependencies).toEqual([]);
    expect(version.steps[0]?.actions).toEqual([]);
  });

  it("reads the answers of the draft, validate and approve calls", () => {
    expect(CfgDraftSchema.parse({ version_id: "v", version_no: 2, created: true }).created).toBe(
      true,
    );
    expect(CfgValidationSchema.parse({ valid: false, problems: ["a"] }).problems).toEqual(["a"]);
    expect(CfgMovedSchema.parse({ version_id: "v", status: "approved" }).status).toBe("approved");
    expect(() => CfgValidationSchema.parse({ valid: true })).toThrow();
  });
});
