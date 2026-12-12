import { createElement, createContext, useContext, useReducer, type ReactNode } from "react";
import type { Archetype, RequirementsConfigItem } from "@mckesson/api-types";

export type ToneOption = "business_professional" | "energetic_engaging";

export type OnboardingDraftState = {
  currentStep: 1 | 2 | 3;
  savedRoute?: string;
  pendingToggles: Record<string, boolean>;
  selectedTone: ToneOption;
  selectedChannels: { sms: boolean; email: boolean };
  // PoC ONLY — recipient override entered via the step-3 inline edit.
  // Falls back to the customer record's primary contact email when undefined.
  recipientEmail?: string;
  isDirty: boolean;
  hasStarted: boolean;
  hydratedArchetype?: Archetype;
  chatConfirmations: Record<number, string>;
};

export type OnboardingDraftAction =
  | { type: "SET_STEP"; payload: 1 | 2 | 3 }
  | { type: "SAVE_PROGRESS"; payload: { route: string; step?: 1 | 2 | 3 } }
  | { type: "TOGGLE_REQUIREMENT"; payload: { id: string; checked: boolean } }
  | { type: "SET_TONE"; payload: ToneOption }
  | { type: "SET_CHANNELS"; payload: Partial<{ sms: boolean; email: boolean }> }
  | { type: "SET_RECIPIENT_EMAIL"; payload: string | undefined }
  | {
      type: "HYDRATE_REQUIREMENTS";
      payload: { archetype: Archetype; items: RequirementsConfigItem[] };
    }
  | { type: "CHAT_CONFIRM"; payload: { topicIndex: number; responseText: string } }
  | { type: "MARK_SAVED" }
  | { type: "SET_STARTED" }
  | { type: "RESET" };

const initialState: OnboardingDraftState = {
  currentStep: 1,
  pendingToggles: {},
  selectedTone: "business_professional",
  selectedChannels: { sms: true, email: true },
  isDirty: false,
  hasStarted: false,
  hydratedArchetype: undefined,
  chatConfirmations: {},
};

function reducer(state: OnboardingDraftState, action: OnboardingDraftAction): OnboardingDraftState {
  switch (action.type) {
    case "SET_STEP":
      return { ...state, currentStep: action.payload };
    case "SAVE_PROGRESS":
      return {
        ...state,
        savedRoute: action.payload.route,
        currentStep: action.payload.step ?? state.currentStep,
        isDirty: false,
      };
    case "TOGGLE_REQUIREMENT":
      return {
        ...state,
        pendingToggles: {
          ...state.pendingToggles,
          [action.payload.id]: action.payload.checked,
        },
        isDirty: true,
      };
    case "SET_TONE":
      return { ...state, selectedTone: action.payload, isDirty: true };
    case "SET_CHANNELS":
      return {
        ...state,
        selectedChannels: { ...state.selectedChannels, ...action.payload },
        isDirty: true,
      };
    case "SET_RECIPIENT_EMAIL":
      return { ...state, recipientEmail: action.payload, isDirty: true };
    case "HYDRATE_REQUIREMENTS":
      // Idempotent: skip if already hydrated for this archetype.
      // Double-gated in useRequirementsConfig hook: also checks !isDirty before dispatching.
      if (state.hydratedArchetype === action.payload.archetype) return state;
      return {
        ...state,
        pendingToggles: Object.fromEntries(
          action.payload.items.filter((i) => i.preselected).map((i) => [i.id, true]),
        ),
        hydratedArchetype: action.payload.archetype,
      };
    case "CHAT_CONFIRM":
      return {
        ...state,
        chatConfirmations: {
          ...state.chatConfirmations,
          [action.payload.topicIndex]: action.payload.responseText,
        },
        isDirty: true,
      };
    case "MARK_SAVED":
      return { ...state, isDirty: false };
    case "SET_STARTED":
      return { ...state, hasStarted: true };
    case "RESET":
      return initialState;
  }
}

type OnboardingDraftContextValue = {
  state: OnboardingDraftState;
  dispatch: React.Dispatch<OnboardingDraftAction>;
};

const OnboardingDraftContext = createContext<OnboardingDraftContextValue | null>(null);

export function OnboardingDraftProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initialState);
  return createElement(OnboardingDraftContext.Provider, { value: { state, dispatch } }, children);
}

export function useOnboardingDraft(): OnboardingDraftContextValue {
  const ctx = useContext(OnboardingDraftContext);
  if (!ctx) {
    throw new Error("useOnboardingDraft must be used within <OnboardingDraftProvider>");
  }
  return ctx;
}
