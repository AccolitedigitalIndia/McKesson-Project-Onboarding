import {
  AdminSettingsSchema,
  API_PATHS,
  HandoffReadinessSchema,
  type AdminSettings,
  type HandoffReadiness,
} from "@mckesson/api-types";
import { useQuery } from "@tanstack/react-query";
import { AccessError } from "./access";

// All staff-app API calls go through here (route files never call fetch).

async function fetchAdminSettings(): Promise<AdminSettings> {
  const res = await fetch(API_PATHS.staffAdminSettings, { credentials: "include" });
  if (!res.ok) throw new AccessError(res.status);
  return AdminSettingsSchema.parse(await res.json());
}

async function fetchHandoffReadiness(onboardingId: string): Promise<HandoffReadiness> {
  const res = await fetch(
    API_PATHS.staffHandoffReadiness.replace(":id", encodeURIComponent(onboardingId)),
    { credentials: "include" },
  );
  if (!res.ok) throw new AccessError(res.status);
  return HandoffReadinessSchema.parse(await res.json());
}

// Refetched often: the milestones move as the workflow progresses.
export function useHandoffReadiness(onboardingId: string) {
  return useQuery({
    queryKey: ["staff", "handoff-readiness", onboardingId],
    queryFn: () => fetchHandoffReadiness(onboardingId),
    refetchInterval: 15_000,
  });
}

export function useAdminSettings() {
  return useQuery({ queryKey: ["staff", "admin-settings"], queryFn: fetchAdminSettings });
}
