import type { AuthUser } from "./provider";

// "Amit Patel" -> "AP", "amit.patel@x.com" -> "AP", "amit@x.com" -> "A".
export function getInitials(user: AuthUser | null | undefined): string {
  const name = user?.name?.trim();
  if (name) {
    const words = name.split(/\s+/);
    const first = words[0]?.[0] ?? "";
    const last = words.length > 1 ? (words[words.length - 1]?.[0] ?? "") : "";
    return (first + last).toUpperCase();
  }
  const local = user?.email?.split("@")[0];
  if (local) {
    const parts = local.split(/[._-]+/).filter(Boolean);
    const first = parts[0]?.[0] ?? "";
    const last = parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? "") : "";
    return (first + last).toUpperCase();
  }
  return "?";
}
