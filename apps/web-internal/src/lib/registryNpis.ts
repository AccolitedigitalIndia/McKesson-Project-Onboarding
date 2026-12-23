/**
 * Ten organisation NPIs that exist, active, in the public NPPES registry (pharmacies, looked up on 2026-12-23).
 * The Start tab picks one at random so the live NPI lookup finds a real answer. Organisations only: no person's number.
 */
export const REGISTRY_NPIS = [
  "1558531244",
  "1508904434",
  "1033722830",
  "1023033586",
  "1922422252",
  "1598618233",
  "1821043027",
  "1922191485",
  "1023176476",
  "1427186188",
] as const;

export function randomRegistryNpi(): string {
  return REGISTRY_NPIS[Math.floor(Math.random() * REGISTRY_NPIS.length)]!;
}
