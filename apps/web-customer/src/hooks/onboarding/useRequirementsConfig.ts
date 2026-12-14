import { useEffect } from "react";
import type { Archetype } from "@mckesson/api-types";
import { useRequirementsConfigQuery } from "../useOnboardingQueries";
import { useOnboardingDraft } from "../../store/onboardingDraft";

export function useRequirementsConfig(archetype: Archetype) {
  const query = useRequirementsConfigQuery(archetype);
  const { state, dispatch } = useOnboardingDraft();

  useEffect(() => {
    // Double-gated: isDirty prevents overwriting user changes;
    // hydratedArchetype prevents re-firing on re-mounts for the same archetype.
    // TODO(F1.3): when isDirty=true and archetype changes, hydration is skipped and
    // stale pendingToggles from the previous archetype remain in the store. Safe for
    // PoC (Step 2 is a stub so archetype never changes mid-session), but F1.3 must
    // clear pendingToggles and re-hydrate when archetype changes regardless of isDirty.
    if (query.data && !state.isDirty && state.hydratedArchetype !== archetype) {
      dispatch({ type: "HYDRATE_REQUIREMENTS", payload: { archetype, items: query.data } });
    }
  }, [query.data, state.isDirty, state.hydratedArchetype, archetype, dispatch]);

  return query;
}
