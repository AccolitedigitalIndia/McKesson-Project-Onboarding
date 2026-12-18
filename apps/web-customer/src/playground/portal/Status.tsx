// The status page: what is waiting on you, what is outstanding, where documents stand.

import { useRef, useState } from "react";
import { Alert, Button, Modal } from "@onboard/ui";
import { CUSTOMER, STATUS_TABS } from "../data/journey";
import { DOCS } from "../data/journey";
import { PreviewButton } from "../ui/preview";
import { effectiveDoc, ownerLabel, progressPercent, statusItems } from "../derive";
import { usePlayground } from "../state";
import { CalendarGlyph, PageHeading, Panel, SectionTitle, StatusChip, cx } from "../ui/common";
import { Tabs, panelId, tabId } from "../ui/Tabs";

export function Status() {
  const { s, role, requestCustomerCenter } = usePlayground();
  const [tab, setTab] = useState<string>("Credit");
  const [open, setOpen] = useState(false);
  const modalBtn = useRef<HTMLButtonElement>(null);
  const items = statusItems(s);
  const waiting = items.filter(
    (i) =>
      i.status === "Waiting on you" &&
      (i.owner === role || (role === "primary" && i.owner === "primary")),
  );
  const outstanding = items.filter((i) => i.status !== "Done");
  const pct = progressPercent(role, s);
  const ready = s.submitted && s.scenarios.accountReady;
  const docs = DOCS.filter((d) => !d.showIf || d.showIf(s.answers));

  return (
    <div className="flex flex-col gap-8">
      <PageHeading>Your onboarding status</PageHeading>

      <div className="grid gap-4 md:grid-cols-2">
        <Panel tone="navy" className="flex flex-col gap-2">
          <p className="type-eyebrow-s opacity-90">Estimated go-live</p>
          {ready ? (
            <p className="type-h4 flex items-center gap-2">
              <CalendarGlyph size={28} /> {CUSTOMER.goLive}
            </p>
          ) : (
            <p className="type-body-l">
              We will confirm your go-live date once your submission and credit review are under
              way. Nothing is needed from you for this.
            </p>
          )}
        </Panel>
        <Panel className="flex flex-col justify-center gap-3">
          <p className="type-body-l text-content-brand font-semibold">{pct}% complete</p>
          <div
            role="progressbar"
            aria-label="Overall progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={pct}
            className="bg-mck-gray-10 h-3 w-full overflow-hidden rounded-full"
          >
            <div className="bg-mck-teal-60 h-full rounded-full" style={{ width: `${pct}%` }} />
          </div>
        </Panel>
      </div>

      <section aria-labelledby="waiting-you" className="flex flex-col gap-3">
        <SectionTitle id="waiting-you">Waiting on you</SectionTitle>
        {waiting.length === 0 ? (
          <Alert type="success">Nothing is waiting on you right now.</Alert>
        ) : (
          <ul className="flex flex-col gap-2">
            {waiting.map((i) => (
              <li key={i.id}>
                <Alert type="warning" title={i.title}>
                  {i.area} · {ownerLabel(i.owner)}
                </Alert>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="outstanding" className="flex flex-col gap-3">
        <SectionTitle id="outstanding">Outstanding items</SectionTitle>
        <ul className="grid gap-2 lg:grid-cols-2">
          {outstanding.map((i) => (
            <li
              key={i.id}
              className="border-border-default bg-surface-default flex flex-wrap items-center justify-between gap-2 rounded-2xl border p-4"
            >
              <div>
                <p className="type-body-m text-content-brand font-semibold">{i.title}</p>
                <p className="type-body-s text-content-muted">
                  {i.area} · Owner: {ownerLabel(i.owner)}
                </p>
              </div>
              <StatusChip status={i.status} />
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="by-area" className="flex flex-col gap-3">
        <SectionTitle id="by-area">By area</SectionTitle>
        <Tabs
          prefix="status"
          label="Areas"
          tabs={STATUS_TABS.map((t) => ({ id: t, label: t }))}
          value={tab}
          onChange={setTab}
        />
        <div
          role="tabpanel"
          id={panelId("status", tab)}
          aria-labelledby={tabId("status", tab)}
          tabIndex={0}
          className="bg-surface-subtle rounded-3xl p-4"
        >
          <ul className="flex flex-col gap-2">
            {items
              .filter((i) => i.tab === tab)
              .map((i) => (
                <li
                  key={i.id}
                  className="bg-surface-default flex flex-wrap items-center justify-between gap-2 rounded-2xl p-4"
                >
                  <div>
                    <p className="type-body-m text-content-brand font-semibold">{i.title}</p>
                    <p className="type-body-s text-content-muted">Owner: {ownerLabel(i.owner)}</p>
                  </div>
                  <StatusChip status={i.status} />
                </li>
              ))}
            {items.filter((i) => i.tab === tab).length === 0 && (
              <li className="type-body-m p-2">Nothing here yet.</li>
            )}
          </ul>
        </div>
      </section>

      <section aria-labelledby="docs-status" className="flex flex-col gap-3">
        <SectionTitle id="docs-status">Your documents</SectionTitle>
        <ul className="flex flex-col">
          {docs.map((d) => {
            const st = effectiveDoc(s, d.id);
            const chip =
              st.status === "rejected"
                ? "Waiting on you"
                : st.status === "pending"
                  ? "Waiting on McKesson"
                  : st.status === "flagged"
                    ? "In progress"
                    : "Not started";
            return (
              <li
                key={d.id}
                className="border-border-default flex flex-wrap items-center justify-between gap-2 border-b py-3"
              >
                <div>
                  <p className="type-body-m text-content-brand">{d.title}</p>
                  <p
                    className={cx(
                      "type-body-s",
                      st.status === "rejected" ? "text-content-error" : "text-content-muted",
                    )}
                  >
                    {st.status === "pending"
                      ? "Pending McKesson review"
                      : st.status === "rejected"
                        ? st.reason
                        : st.status === "flagged"
                          ? "Your specialist will follow up"
                          : "Not uploaded yet"}
                  </p>
                  {st.status === "pending" && st.fileName && (
                    <PreviewButton title={d.title} fileName={st.fileName} />
                  )}
                </div>
                <StatusChip status={chip} />
              </li>
            );
          })}
        </ul>
      </section>

      <section aria-labelledby="comms" className="flex flex-col gap-3">
        <SectionTitle id="comms">Communications log</SectionTitle>
        <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {s.log.map((l, i) => (
            <li key={i} className="border-border-default bg-surface-default rounded-2xl border p-4">
              <p className="type-eyebrow-s text-content-muted">{l.when}</p>
              <p className="type-body-m text-content-brand mt-1">{l.text}</p>
            </li>
          ))}
        </ol>
      </section>

      <Panel tone="subtle" className="flex flex-wrap items-center justify-between gap-4">
        <div className="max-w-xl">
          <SectionTitle>Customer Center access</SectionTitle>
          <p className="type-body-m text-mck-navy-80">
            This is a separate request. It does not change your onboarding, and it is handled apart
            from this packet.
          </p>
        </div>
        <Button
          variant="secondary"
          aria-disabled={s.customerCenterRequested}
          onClick={() => {
            if (!s.customerCenterRequested) {
              requestCustomerCenter();
              setOpen(true);
            }
          }}
        >
          {s.customerCenterRequested ? "Request sent" : "Request access"}
        </Button>
      </Panel>

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title="We got your request."
        description="A separate Customer Center request was created. Your onboarding is not affected."
        initialFocusRef={modalBtn}
      >
        <Button ref={modalBtn} fullWidth onClick={() => setOpen(false)}>
          Done
        </Button>
      </Modal>
    </div>
  );
}
