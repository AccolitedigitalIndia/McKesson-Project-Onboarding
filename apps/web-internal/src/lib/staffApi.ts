import { AdminSettingsSchema, API_PATHS, type AdminSettings } from "@onboard/api-types";
import { useQuery } from "@tanstack/react-query";
import { AccessError } from "./access";

// All staff-app API calls go through here (route files never call fetch).

async function fetchAdminSettings(): Promise<AdminSettings> {
  const res = await fetch(API_PATHS.staffAdminSettings, { credentials: "include" });
  if (!res.ok) throw new AccessError(res.status);
  return AdminSettingsSchema.parse(await res.json());
}

export function useAdminSettings() {
  return useQuery({ queryKey: ["staff", "admin-settings"], queryFn: fetchAdminSettings });
}
