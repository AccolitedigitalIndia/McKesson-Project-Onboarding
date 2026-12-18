// Feature flags for the playground. Read once at load.
//
// CSMP, DUA, PCD and HealthMart items are not part of the Provider pilot. They stay behind this
// flag, which is off unless VITE_FF_NON_PILOT_FORMS=true is set at build or dev-server start.

export const FEATURES = {
  nonPilotForms: import.meta.env.VITE_FF_NON_PILOT_FORMS === "true",
} as const;
