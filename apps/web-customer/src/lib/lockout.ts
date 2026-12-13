import { getEnv } from "@mckesson/api-types";

// How long Okta's lockout policy keeps an account locked before it unlocks by
// itself. A product/Okta decision (TBC), so the locked screen only mentions it
// when VITE_LOCKOUT_AUTO_UNLOCK_MINUTES is set to a whole number of minutes.
export function autoUnlockMinutes(): number | undefined {
  const value = getEnv("VITE_LOCKOUT_AUTO_UNLOCK_MINUTES", "").trim();
  if (!/^\d{1,4}$/.test(value)) return undefined;
  const minutes = Number(value);
  return minutes > 0 ? minutes : undefined;
}
