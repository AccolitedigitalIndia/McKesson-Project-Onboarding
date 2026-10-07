// Temporal adapter interfaces -- in-memory implementation for PoC

export interface WorkflowStep {
  id: string;
  name: string;
  status: "pending" | "running" | "completed" | "failed";
}

export interface WorkflowExecution {
  id: string;
  workflowType: string;
  steps: WorkflowStep[];
  startedAt: string;
  completedAt?: string;
}

export interface WorkflowAdapter {
  start(workflowType: string, input: unknown): Promise<WorkflowExecution>;
  getStatus(executionId: string): Promise<WorkflowExecution>;
  cancel(executionId: string): Promise<void>;
}
