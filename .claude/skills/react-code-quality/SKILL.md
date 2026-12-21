---
name: react-code-quality
description: Generic React and TypeScript code-quality standards (hooks, state, rendering, typing, accessibility, performance, security, testing) to apply when writing or reviewing any frontend change. Use from react-reviewer and generic-code-reviewer, or when asked for a quality pass on React/TS code. Project-specific rules (TanStack conventions, @mckesson/api-types, tokens, tenancy) live in the react-reviewer agent, not here.
tags:
  - react
  - typescript
  - code-quality
  - code-review
---

# React / TypeScript code quality (generic standards)

Apply to changed code only unless asked for an audit. Project rules (TanStack Query/Router/Form, `@mckesson/api-types`, design tokens, tenant isolation) are in `react-reviewer`; do not repeat them, and do not flag what eslint/prettier/tsc already enforce — run `pnpm lint`, `pnpm typecheck`, `pnpm test` instead.

Severity: **Blocker** = broken behaviour, security hole, data exposure. **Should fix** = real risk or maintenance cost. **Nit** = taste.

## 1. Hooks and effects
- Rules of hooks: no conditional or looped hooks; hooks only in components or custom `use*` hooks.
- Dependency arrays are complete and honest; do not silence `exhaustive-deps` — restructure instead.
- You might not need an effect: derive values during render; handle user actions in event handlers; reset state with a `key`, not an effect.
- Effects clean up what they start (listeners, timers, subscriptions, `AbortController`); no setState after unmount, no stale-response races.
- No effect that sets state which triggers the same effect (loops); no effect chains that sync two pieces of state.
- Custom hooks have one purpose and a stable, typed return.

## 2. State
- Keep state minimal and as local as possible; lift only when two siblings need it.
- Never store what can be computed (filtered lists, totals, "isValid"); never duplicate props into state.
- Never mutate state or props (`push`, `sort`, `splice`, property assignment); copy first (`toSorted`, spread).
- Updates that depend on previous state use the functional form.
- Related fields that change together use one object or a reducer, not five `useState`s.
- Context is for rarely-changing values; a context whose value changes often re-renders every consumer — split it or memoise the value.

## 3. Rendering and components
- Stable, unique `key`s (an id, not the index, for lists that reorder, filter or insert).
- No components defined inside other components; no new object/array/function literals passed to memoised children when it defeats memoisation.
- Components stay small and single-purpose; flag ~200+ line components, >7 props, or JSX nested >4 deep — extract.
- Prefer composition (`children`, slots) over boolean prop flags that switch behaviour.
- Conditional rendering handles every state: loading, error, empty, success. Beware `{count && <X/>}` rendering `0`.
- Side-effect-free render: no fetching, no `Date.now()`/`Math.random()` in render when it changes output.
- Do not index into possibly-empty data without a guard.

## 4. TypeScript
- No `any`; use `unknown` and narrow. No `as` casts to silence the compiler, no `!` without a justification comment, `@ts-expect-error` with a reason instead of `@ts-ignore`.
- Model states with discriminated unions, not a pile of optional booleans (`isLoading`, `isError`, `data?`).
- Closed value sets are `as const` / union literals / enums, not `string`.
- Props types are explicit and minimal; use `ComponentProps<'button'>` to extend native elements; event handlers use the real event types.
- External data (API, `localStorage`, URL params, `JSON.parse`) is validated (Zod) before it is trusted.
- Exhaustive `switch` on unions with a `never` check.
- Exported functions have explicit return types when inference would leak an internal type.

## 5. Accessibility
- Native elements first: `button` for actions, `a`/`Link` for navigation, `label` bound to every input, `fieldset/legend` for groups. No clickable `div`.
- Everything is keyboard operable with a visible focus; dialogs trap and restore focus and close on `Esc`.
- `alt` on images (empty for decorative), accessible names on icon-only buttons, `aria-*` only when native semantics fall short and kept in sync with state (`aria-expanded`, `aria-current`, `aria-invalid`).
- Errors and async status are announced (`role="alert"` / `aria-live`); never rely on colour alone; contrast meets WCAG AA.
- Headings are in order; page has one `h1`; link text makes sense out of context.
- Respect `prefers-reduced-motion`.

## 6. Performance (only when it matters)
- Lazy-load heavy routes/components; flag large new dependencies and whole-library imports (`import _ from 'lodash'`).
- Long lists (hundreds+) are virtualised or paginated.
- `useMemo`/`useCallback`/`memo` only with a measured or obvious reason; unnecessary ones are noise, missing ones on an expensive child with unstable props are a finding.
- No heavy work in render; debounce/throttle input-driven work; avoid layout thrash.
- Images sized and lazy-loaded; no layout shift from late content.
- Avoid re-render storms from context or store selectors that return new objects each time.

## 7. Security
- `dangerouslySetInnerHTML` only with sanitised input (DOMPurify); never with user or API text.
- URLs from data (`href`, `src`, `window.open`, redirects) are checked for scheme (`https:`/relative only; block `javascript:`) and redirect targets are allow-listed.
- `target="_blank"` has `rel="noopener noreferrer"`.
- No secrets, tokens or PII in source, bundles, `localStorage`, query strings or console output; `VITE_*` values are public.
- Client-side permission checks are display only; the server enforces.
- No `eval`/`new Function`; third-party scripts and `postMessage` handlers check origin.

## 8. Readability and structure
- Names describe intent (`handleSave`, `isDisabled`); components PascalCase, hooks `useX`, one component per file for non-trivial ones.
- Logic that is not UI (formatting, calculations, mapping) lives in plain testable functions, not in JSX.
- No dead code, commented-out code, leftover `console.log`, or stray TODOs without an owner.
- No copy-paste of a block a third time; no premature abstraction either.
- Magic numbers/strings become named constants; user-visible text is not scattered through logic.
- Imports ordered, no deep relative `../../..` chains where an alias exists, no circular imports.
- Errors are handled where the user can act on them: an error boundary around risky subtrees, a visible message, never a blank screen or a silent `catch {}`.

## 9. Tests
- New components, hooks and logic have tests; bug fixes get a regression test.
- Query by role, label or text as a user would; avoid test ids and implementation details; use `userEvent`, not `fireEvent`.
- Assert visible behaviour (what the user sees, what was submitted), not state or internal calls.
- Cover loading, error, empty and permission-denied states, and keyboard paths for interactive widgets.
- Mock at the network boundary; no real timers or network; await async UI with `findBy*`/`waitFor`, never arbitrary sleeps.
- Tests are independent, and clean up (RTL does this automatically; reset mocks between tests).
- Snapshots only for small, stable output.

## Reporting
For each finding: `file:line`, the problem, the concrete failure it causes (what the user sees or what breaks), and a fix. Skip anything eslint/prettier/tsc handles. If nothing is wrong, say so — do not invent findings.
