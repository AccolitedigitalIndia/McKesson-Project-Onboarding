/** A step "S0N" (Step N) has sub-steps "SN1", "SN2", ... that the playback page draws inside Step N
 *  (S03 Step 3: Customer setup holds S31 and S32, the intake of each external team). Ticking the step
 *  in the grid shows its sub-steps too, so the intake tasks and events appear under Step 3. */
export function stepWithSubSteps(code: string, allCodes: readonly string[]): string[] {
  const parent = /^S0(\d)$/.exec(code);
  if (!parent) return [code];
  const sub = new RegExp(`^S${parent[1]}[1-9]$`);
  return [code, ...allCodes.filter((c) => sub.test(c))];
}

/** The step number a runner step code belongs to: S03 and S31 are Step 3, S41 is Step 4, S05 is Step 5. */
export function stepNumberOf(code: string): number | null {
  const m = /^S0?(\d)/.exec(code);
  return m ? Number(m[1]) : null;
}

/** True when nothing is selected, or a selected step is in Step `tabStep` of the playback page. */
export function tabStepSelected(selected: ReadonlySet<string>, tabStep: number): boolean {
  return selected.size === 0 || [...selected].some((c) => stepNumberOf(c) === tabStep);
}
