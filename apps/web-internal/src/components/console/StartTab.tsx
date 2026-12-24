import { randomRegistryNpi } from "../../lib/registryNpis";
import type { WfEventAccepted } from "@mckesson/api-types";
import { InfoIcon } from "@mckesson/ui";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  EMPTY_SITE,
  StartFormError,
  buildStartEvent,
  defaultValuesJson,
  pickFreeSalesforceId,
  contactEmailFromName,
  customerCodeFromName,
  opportunityIdFromName,
  salesforceIdFromName,
  salesforceNote,
  type NoteTone,
  type SiteInput,
  type StartForm,
} from "../../lib/consolePayloads";
import {
  isSalesforceIdFree,
  useCustomerNameCheck,
  useReportUnauthorized,
  useSalesforceIdCheck,
  useSendEvent,
  useStartOptions,
  useTenantCode,
} from "../../lib/wfConsoleApi";
import { PayloadEditorDialog } from "./PayloadEditorDialog";
import {
  Card,
  ConsoleButton,
  EventTag,
  Muted,
  Problem,
  errorText,
  inputClass,
} from "./consoleParts";

const DEBOUNCE_MS = 250;

function useDebounced<T>(value: T, ms = DEBOUNCE_MS): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}

const TONE: Record<NoteTone, string> = {
  ok: "text-green-700",
  warn: "text-amber-700",
  bad: "text-error-text",
};

function SalesforceNote({ id, field }: { id: string; field: "customer" | "site" }) {
  const check = useSalesforceIdCheck(useDebounced(id));
  const reportUnauthorized = useReportUnauthorized();
  // An ended session takes the person to sign in.
  useEffect(() => {
    if (check.error) reportUnauthorized(check.error);
  }, [check.error, reportUnauthorized]);
  if (!id.trim() || !check.data) return null;
  const note = salesforceNote(check.data, field);
  return (
    <span title={note.text} className={"text-xs " + TONE[note.tone]}>
      {note.text}
    </span>
  );
}

const SITE_FIELDS: { key: keyof SiteInput; label: string; placeholder?: string }[] = [
  { key: "name", label: "Site name *" },
  { key: "sf", label: "Salesforce Account id *", placeholder: "001..." },
  { key: "line1", label: "Street" },
  { key: "city", label: "City" },
  { key: "state", label: "State" },
  { key: "zip", label: "ZIP" },
  { key: "dea", label: "DEA number" },
  { key: "licState", label: "License state" },
  { key: "licType", label: "License type" },
];

function Field({
  label,
  hint,
  error,
  note,
  action,
  children,
}: {
  label: string;
  hint?: string;
  error?: string | null;
  note?: string | null;
  action?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <label className="flex flex-col gap-1 text-sm">
      <span className="text-slate-80 inline-flex items-center gap-1">
        {label}
        {hint ? (
          // The hint is a mouse tooltip only (touch and keyboard get none): it stays out of the
          // accessible name of the input, which the whole <label> would otherwise carry.
          <span aria-hidden="true" title={hint} className="text-slate-60 inline-flex cursor-help">
            <InfoIcon size={16} />
          </span>
        ) : null}
      </span>
      {children}
      {error ? (
        <span role="alert" className="text-error-text text-xs">
          {error}
        </span>
      ) : null}
      {note ? <span className="text-slate-60 text-xs">{note}</span> : null}
      {action}
    </label>
  );
}

const NAME_TAKEN = "A customer with this name already exists. Choose a different name.";
const NAME_CHECK_FAILED = "Could not check the customer name. Try again.";
const NAME_CHECKING = "Checking the customer name...";

// The form plus one stable id per child site (parallel to `sites`): a row keeps its React identity,
// and so its focus and its debounced Salesforce note, when a row above it is removed.
type StartState = StartForm & { siteIds: number[] };

/** Starts an onboarding: fills in the start event (E01) and fires it at POST /events. */
export function StartTab({ onStarted }: { onStarted: (onboardingId: string) => void }) {
  const options = useStartOptions();
  const send = useSendEvent();
  const reportUnauthorized = useReportUnauthorized();
  const nextSiteId = useRef(0);
  const [form, setForm] = useState<StartState>(() => ({
    opportunityId: "",
    customerType: "",
    customerName: "Patel Ophthalmology",
    customerCode: "",
    contactEmail: "",
    // one of ten real, active organisations of the public NPI registry, so the live lookup finds it
    npi: randomRegistryNpi(),
    salesforceId: "",
    valuesJson: "",
    sites: [],
    siteIds: [],
  }));
  // The customer code follows the opportunity id until the person writes their own.
  const [ownCode, setOwnCode] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [preview, setPreview] = useState<object | null>(null);

  const patch = (changes: Partial<StartForm>) => setForm((state) => ({ ...state, ...changes }));

  // The customer type: one of the types at random, once the types are known.
  const types = options.data?.customer_types;
  useEffect(() => {
    if (!types) return;
    setForm((state) =>
      state.customerType && types.includes(state.customerType)
        ? state
        : {
            ...state,
            customerType: types[Math.floor(Math.random() * types.length)] ?? "",
          },
    );
  }, [types]);

  // A Salesforce id nobody has, so the start is not refused for a duplicate.
  async function freshSalesforceId(avoid: string[] = []): Promise<string> {
    let id = "";
    try {
      id = await pickFreeSalesforceId(isSalesforceIdFree, avoid);
    } catch (error) {
      // An ended session takes the person to sign in (this check is not a query the page sees).
      if (reportUnauthorized(error)) return "";
    }
    if (!id) setMessage("Could not check for a free Salesforce Account id: type one yourself.");
    return id;
  }
  // The contact email (and the values that name it) follow the customer name until the person
  // types an email.
  const [ownEmail, setOwnEmail] = useState(false);
  useEffect(() => {
    if (ownEmail) return;
    const email = contactEmailFromName(form.customerName);
    setForm((state) =>
      state.contactEmail === email
        ? state
        : {
            ...state,
            contactEmail: email,
            valuesJson: defaultValuesJson(email, state.customerName),
          },
    );
  }, [ownEmail, form.customerName]);
  // The opportunity id follows the customer name until the person types one.
  const [ownOpp, setOwnOpp] = useState(false);
  useEffect(() => {
    if (ownOpp) return;
    const id = opportunityIdFromName(form.customerName);
    setForm((state) => (state.opportunityId === id ? state : { ...state, opportunityId: id }));
  }, [ownOpp, form.customerName]);
  // The customer's Salesforce Account id follows the customer name until the person types one.
  const [ownSfId, setOwnSfId] = useState(false);
  useEffect(() => {
    if (ownSfId) return;
    const id = salesforceIdFromName(form.customerName);
    setForm((state) => (state.salesforceId === id ? state : { ...state, salesforceId: id }));
  }, [ownSfId, form.customerName]);

  const opportunity = useDebounced(form.opportunityId);
  // The box follows the customer name until the person types their own code.
  useEffect(() => {
    if (ownCode) return;
    const code = customerCodeFromName(form.customerName);
    setForm((state) => (state.customerCode === code ? state : { ...state, customerCode: code }));
  }, [ownCode, form.customerName]);
  const shown = useTenantCode(opportunity, form.customerCode.trim() || undefined).data;

  const codeHint = shown
    ? `${ownCode ? "Your own customer code" : "Customer code made from the customer name"} | simulated HIBCC: ${
        shown.simulated_hibcc_finds_a_hin
          ? "finds a HIN (odd ending)"
          : "finds no HIN (even or letter ending)"
      }`
    : undefined;

  const typedName = form.customerName.trim();
  const debouncedName = useDebounced(form.customerName);
  const nameCheck = useCustomerNameCheck(debouncedName);
  // An ended session takes the person to sign in.
  useEffect(() => {
    if (nameCheck.error) reportUnauthorized(nameCheck.error);
  }, [nameCheck.error, reportUnauthorized]);
  const nameTaken = nameCheck.data?.taken === true && nameCheck.data.name === typedName;
  // Start waits until the check has answered for the name as it is now (the server decides anyway).
  const nameUnsettled =
    typedName !== "" &&
    !nameTaken &&
    (debouncedName.trim() !== typedName ||
      nameCheck.isFetching ||
      nameCheck.isPending ||
      (nameCheck.isSuccess && nameCheck.data.name !== typedName));
  const nameCheckFailed = typedName !== "" && nameCheck.isError && !nameUnsettled;
  const nameBlocked = nameTaken || nameUnsettled || nameCheckFailed;
  // The form is deliberately stricter than the server: the server lets a repeat start of the case's
  // own tenant (same Salesforce account or code) through, here any existing customer with this name
  // blocks Start.

  const startType = options.data?.event_type ?? null;
  const built = useMemo<{ event?: object; error?: string }>(() => {
    try {
      return { event: buildStartEvent(startType, form) as object };
    } catch (error) {
      return { error: error instanceof StartFormError ? error.message : errorText(error) };
    }
  }, [startType, form]);

  function afterStart(accepted: WfEventAccepted) {
    setMessage(
      `${accepted.status}${accepted.started ? ": onboarding created" : ": nothing new (same opportunity)"}. The same customer name gives the same ids: change the customer name for another onboarding.`,
    );
    setOwnCode(false);
    setOwnOpp(false);
    setOwnEmail(false);
    setOwnSfId(false);
    if (accepted.onboarding_case_uid) onStarted(accepted.onboarding_case_uid);
  }

  async function fire() {
    if (!built.event) return setMessage(built.error ?? null);
    if (nameTaken) return setMessage(NAME_TAKEN);
    if (nameCheckFailed) return setMessage(NAME_CHECK_FAILED);
    if (nameUnsettled) return setMessage(NAME_CHECKING);
    try {
      afterStart(await send.mutateAsync(built.event));
    } catch (error) {
      setMessage(errorText(error));
    }
  }

  function setSite(index: number, changes: Partial<SiteInput>) {
    setForm((state) => ({
      ...state,
      sites: state.sites.map((site, i) => (i === index ? { ...site, ...changes } : site)),
    }));
  }

  async function addSite() {
    const taken = [form.salesforceId.trim(), ...form.sites.map((s) => s.sf.trim())];
    const rowId = nextSiteId.current++;
    setForm((state) => ({
      ...state,
      sites: [...state.sites, { ...EMPTY_SITE }],
      siteIds: [...state.siteIds, rowId],
    }));
    const id = await freshSalesforceId(taken);
    // The row is found by its id: it may have moved (or gone) while the check ran.
    setForm((state) => {
      const at = state.siteIds.indexOf(rowId);
      if (at < 0) return state;
      return {
        ...state,
        sites: state.sites.map((site, i) => (i === at && !site.sf ? { ...site, sf: id } : site)),
      };
    });
  }

  function removeSite(rowId: number) {
    setForm((state) => {
      const at = state.siteIds.indexOf(rowId);
      if (at < 0) return state;
      return {
        ...state,
        sites: state.sites.filter((_, i) => i !== at),
        siteIds: state.siteIds.filter((id) => id !== rowId),
      };
    });
  }

  return (
    <Card title="Start a new onboarding">
      <Muted>
        Fires the start event (E01). The Salesforce Account id and the customer code are made from
        the customer name as you type it, and so are the opportunity id and the contact email;
        change them to use your own.
      </Muted>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <Field label="Opportunity id">
          <input
            value={form.opportunityId}
            onChange={(event) => {
              const value = event.target.value;
              patch({ opportunityId: value });
              setOwnOpp(value.trim() !== "" && value !== opportunityIdFromName(form.customerName));
            }}
            className={inputClass}
          />
        </Field>
        <Field label="Customer type">
          <select
            value={form.customerType}
            onChange={(event) => patch({ customerType: event.target.value })}
            className={inputClass}
          >
            {options.isPending ? <option value="">(loading)</option> : null}
            {options.isError ? <option value="">(not loaded)</option> : null}
            {(types ?? []).map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </Field>
        <Field
          label="Customer name"
          hint="The customer's name, shown as Customer name on the case in the staff app. It must be unique: another customer cannot have the same name (case and spaces ignored)."
          error={nameTaken ? NAME_TAKEN : nameCheckFailed ? NAME_CHECK_FAILED : null}
          note={nameUnsettled ? NAME_CHECKING : null}
          action={
            nameCheckFailed ? (
              <button
                type="button"
                onClick={() => void nameCheck.refetch()}
                className="text-slate-80 w-fit cursor-pointer text-xs font-semibold underline"
              >
                Retry
              </button>
            ) : null
          }
        >
          <input
            value={form.customerName}
            aria-invalid={nameTaken}
            onChange={(event) => patch({ customerName: event.target.value })}
            className={inputClass + (nameTaken ? " border-error-text" : "")}
          />
        </Field>
        <Field label="Customer code" hint={codeHint}>
          <input
            value={form.customerCode}
            placeholder="made from the customer name"
            title="Made from the customer name. Change it to use your own."
            onChange={(event) => {
              const value = event.target.value;
              patch({ customerCode: value });
              setOwnCode(
                value.trim() !== "" && value.trim() !== customerCodeFromName(form.customerName),
              );
            }}
            className={inputClass}
          />
        </Field>
        <Field label="Contact email">
          <input
            value={form.contactEmail}
            title="Made from the customer name. Change it to use your own."
            onChange={(event) => {
              const value = event.target.value;
              setOwnEmail(value.trim() !== "" && value !== contactEmailFromName(form.customerName));
              patch({
                contactEmail: value,
                valuesJson: defaultValuesJson(value, form.customerName),
              });
            }}
            className={inputClass}
          />
        </Field>
        <Field label="Organization NPI *">
          <input
            value={form.npi}
            maxLength={20}
            title="Required: step S01 looks the organization up by its NPI and cannot finish without it."
            onChange={(event) => patch({ npi: event.target.value })}
            className={inputClass}
          />
        </Field>
        <Field label="Salesforce Account id *">
          <input
            value={form.salesforceId}
            placeholder="001..."
            title="Required. Made from the customer name; type another to use your own. The customer's (parent) Account in Salesforce: the same id again is the same customer, with another onboarding."
            onChange={(event) => {
              const value = event.target.value;
              patch({ salesforceId: value });
              setOwnSfId(value.trim() !== "" && value !== salesforceIdFromName(form.customerName));
            }}
            className={inputClass}
          />
          <SalesforceNote id={form.salesforceId} field="customer" />
        </Field>
      </div>

      <div className="mt-4">
        <b>Child sites</b>{" "}
        <span className="text-slate-80 text-sm">
          (optional). The customer name above is the parent account. Each site below becomes a child
          site of it and brings its own details. A site needs its Salesforce Account id.
        </span>
        {form.sites.map((site, index) => (
          <div
            key={form.siteIds[index]}
            className="border-slate-20 mt-2 grid gap-2 rounded border p-2 md:grid-cols-3"
          >
            {SITE_FIELDS.map((f) => (
              <Field key={f.key} label={f.label}>
                <input
                  value={site[f.key]}
                  placeholder={f.placeholder}
                  onChange={(event) => setSite(index, { [f.key]: event.target.value })}
                  className={inputClass}
                />
                {f.key === "sf" ? <SalesforceNote id={site.sf} field="site" /> : null}
              </Field>
            ))}
            <div>
              <ConsoleButton onClick={() => removeSite(form.siteIds[index] ?? -1)}>
                Remove this site
              </ConsoleButton>
            </div>
          </div>
        ))}
      </div>

      <div className="mt-4">
        <Field label="Values (JSON): only the values part. “Show full payload...” opens the whole event.">
          <textarea
            value={form.valuesJson}
            onChange={(event) => patch({ valuesJson: event.target.value })}
            className="border-slate-40 h-28 w-full rounded border p-2 font-mono text-xs"
          />
        </Field>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <ConsoleButton onClick={() => void addSite()}>+ Add a child site</ConsoleButton>
        <ConsoleButton primary disabled={send.isPending || nameBlocked} onClick={() => void fire()}>
          Fire start event
        </ConsoleButton>
        {startType ? <EventTag type={startType} /> : null}
        <ConsoleButton
          title="See and edit the whole event before it is sent"
          onClick={() => (built.event ? setPreview(built.event) : setMessage(built.error ?? null))}
        >
          Show full payload...
        </ConsoleButton>
        <span className="text-slate-80 text-sm">
          {options.isError ? (
            `could not load: ${errorText(options.error)}`
          ) : startType ? (
            <EventTag type={startType} />
          ) : options.isSuccess ? (
            "no start event is configured"
          ) : (
            ""
          )}
        </span>
      </div>
      {message ? (
        <div role="status" className="bg-slate-10 mt-2 rounded p-2 font-mono text-xs">
          {message}
        </div>
      ) : null}
      {send.isError && !message ? <Problem>{errorText(send.error)}</Problem> : null}
      {preview ? (
        <PayloadEditorDialog
          open
          title="Start a new onboarding: the full event"
          payload={preview}
          onClose={() => setPreview(null)}
          onSent={afterStart}
        />
      ) : null}
    </Card>
  );
}
