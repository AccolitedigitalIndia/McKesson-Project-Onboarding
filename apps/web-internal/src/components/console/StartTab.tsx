import type { WfEventAccepted } from "@mckesson/api-types";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  EMPTY_SITE,
  StartFormError,
  buildStartEvent,
  defaultValuesJson,
  pickFreeSalesforceId,
  randomOpportunityId,
  salesforceNote,
  type NoteTone,
  type SiteInput,
  type StartForm,
} from "../../lib/consolePayloads";
import {
  isSalesforceIdFree,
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
const PREFERRED_TYPE = "independent_pharmacy"; // the hero customer's type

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

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-sm">
      <span className="text-slate-80">{label}</span>
      {children}
    </label>
  );
}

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
    opportunityId: randomOpportunityId(),
    customerType: "",
    customerName: "Patel Ophthalmology",
    customerCode: "",
    contactEmail: "dr.patel@example.invalid",
    npi: "1234567893",
    salesforceId: "",
    valuesJson: defaultValuesJson("dr.patel@example.invalid", "Patel Ophthalmology"),
    sites: [],
    siteIds: [],
  }));
  // The customer code follows the opportunity id until the person writes their own.
  const [ownCode, setOwnCode] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [preview, setPreview] = useState<object | null>(null);

  const patch = (changes: Partial<StartForm>) => setForm((state) => ({ ...state, ...changes }));

  // The customer type: the hero customer's, once the types are known.
  const types = options.data?.customer_types;
  useEffect(() => {
    if (!types) return;
    setForm((state) =>
      state.customerType && types.includes(state.customerType)
        ? state
        : {
            ...state,
            customerType: types.includes(PREFERRED_TYPE) ? PREFERRED_TYPE : (types[0] ?? ""),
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
  useEffect(() => {
    let cancelled = false;
    void freshSalesforceId().then((id) => {
      if (!cancelled)
        setForm((state) => (state.salesforceId ? state : { ...state, salesforceId: id }));
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const opportunity = useDebounced(form.opportunityId);
  const made = useTenantCode(opportunity);
  const typed = form.customerCode.trim();
  const typedCode = ownCode && typed !== "" && typed !== made.data?.tenant_code ? typed : undefined;
  const own = useTenantCode(opportunity, typedCode);
  const shown = typedCode ? own.data : made.data;
  // The box follows the made code until the person types their own.
  useEffect(() => {
    if (!ownCode && made.data)
      setForm((state) => ({ ...state, customerCode: made.data.tenant_code }));
  }, [ownCode, made.data]);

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
      `${accepted.status}${accepted.started ? ": onboarding created" : ": nothing new (same opportunity)"}`,
    );
    setOwnCode(false);
    patch({ opportunityId: randomOpportunityId(), customerCode: "" });
    void freshSalesforceId().then((id) => patch({ salesforceId: id }));
    if (accepted.onboarding_case_uid) onStarted(accepted.onboarding_case_uid);
  }

  async function fire() {
    if (!built.event) return setMessage(built.error ?? null);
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
        Fires the start event (E01). The customer code is made from the opportunity id as you type
        it; change it to use your own.
      </Muted>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <Field label="Opportunity id">
          <input
            value={form.opportunityId}
            onChange={(event) => patch({ opportunityId: event.target.value })}
            className={inputClass}
          />
          {shown ? (
            <span className="text-slate-80 text-xs">
              {typedCode && shown.tenant_code !== made.data?.tenant_code
                ? "your own customer code"
                : "customer code made from the opportunity id"}
              {" | simulated HIBCC: "}
              {shown.simulated_hibcc_finds_a_hin
                ? "finds a HIN (odd ending)"
                : "finds no HIN (even or letter ending)"}
            </span>
          ) : null}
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
        <Field label="Customer name">
          <input
            value={form.customerName}
            onChange={(event) => patch({ customerName: event.target.value })}
            className={inputClass}
          />
        </Field>
        <Field label="Customer code">
          <input
            value={form.customerCode}
            placeholder="made from the opportunity id"
            title="Filled in as you type the opportunity id. Change it to use your own."
            onChange={(event) => {
              const value = event.target.value;
              patch({ customerCode: value });
              setOwnCode(value.trim() !== "" && value.trim() !== made.data?.tenant_code);
            }}
            className={inputClass}
          />
        </Field>
        <Field label="Contact email">
          <input
            value={form.contactEmail}
            onChange={(event) =>
              patch({
                contactEmail: event.target.value,
                valuesJson: defaultValuesJson(event.target.value, form.customerName),
              })
            }
            className={inputClass}
          />
        </Field>
        <Field label="Organization NPI *">
          <input
            value={form.npi}
            maxLength={20}
            title="Required: step S02 looks the organization up by its NPI and cannot finish without it."
            onChange={(event) => patch({ npi: event.target.value })}
            className={inputClass}
          />
        </Field>
        <Field label="Salesforce Account id *">
          <input
            value={form.salesforceId}
            placeholder="001..."
            title="Required. The customer's (parent) Account in Salesforce. The same id again is the same customer, with another onboarding."
            onChange={(event) => patch({ salesforceId: event.target.value })}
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
        <ConsoleButton primary disabled={send.isPending} onClick={() => void fire()}>
          Fire start event
        </ConsoleButton>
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
