import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useConsoleKey, useInbox, useOutbox, useRetryAction } from "../../lib/wfConsoleApi";
import {
  ConsoleButton,
  DataTable,
  EventTag,
  Muted,
  Problem,
  Tag,
  errorText,
  when,
} from "./consoleParts";

function OnlyThis({
  checked,
  onChange,
  disabled,
  title,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  disabled: boolean;
  title?: string;
}) {
  return (
    <label className="text-sm" title={title}>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />{" "}
      only the selected workflow
    </label>
  );
}

/** The events received: the latest, for the chosen onboarding or for all. */
export function InboxTab({ selectedId }: { selectedId: string }) {
  const queryClient = useQueryClient();
  const consoleKey = useConsoleKey();
  // A hard limit: the Inbox shows only the chosen onboarding's events, never all of them.
  const inbox = useInbox(selectedId || null);
  return (
    <div>
      <div className="mb-3 flex items-center gap-3">
        <ConsoleButton onClick={() => void queryClient.invalidateQueries({ queryKey: consoleKey })}>
          Refresh
        </ConsoleButton>
        <OnlyThis
          checked
          onChange={() => undefined}
          disabled
          title="Fixed: the Inbox shows only the selected case's events"
        />
      </div>
      {!selectedId ? <Muted>Pick a workflow in the Workflows tab.</Muted> : null}
      {selectedId && inbox.isError ? <Problem>{errorText(inbox.error)}</Problem> : null}
      {selectedId && inbox.isPending ? <Muted>Loading...</Muted> : null}
      {selectedId && inbox.data ? (
        <DataTable
          head={["Received", "Event", "Action", "Status", "Attempts", "Error"]}
          rows={inbox.data.map((i) => ({
            key: i.inbox_uid,
            cells: [
              when(i.received_at),
              <EventTag key="e" type={i.event_type} />,
              i.actions.length > 0 ? (
                <div key="a">
                  {i.actions.map((action) => (
                    <div key={action}>{action}</div>
                  ))}
                </div>
              ) : (
                <span key="a" className="text-slate-80">
                  none (recorded only)
                </span>
              ),
              i.status,
              i.attempts,
              i.last_error ?? "",
            ],
          }))}
        />
      ) : null}
    </div>
  );
}

/** The actions the controller decided on, with their delivery status. A dead letter can be retried. */
export function OutboxTab({ selectedId }: { selectedId: string }) {
  const queryClient = useQueryClient();
  const consoleKey = useConsoleKey();
  const [only, setOnly] = useState(true);
  const outbox = useOutbox(only && selectedId ? selectedId : null);
  const retry = useRetryAction();
  const [retried, setRetried] = useState<Record<string, string>>({});

  async function retryOne(actionId: string) {
    try {
      await retry.mutateAsync(actionId);
      setRetried((state) => ({ ...state, [actionId]: " queued again" }));
    } catch (error) {
      setRetried((state) => ({ ...state, [actionId]: ` ${errorText(error)}` }));
    }
  }

  return (
    <div>
      <div className="mb-3 flex items-center gap-3">
        <ConsoleButton onClick={() => void queryClient.invalidateQueries({ queryKey: consoleKey })}>
          Refresh
        </ConsoleButton>
        <OnlyThis checked={only} onChange={setOnly} disabled={!selectedId} />
      </div>
      {outbox.isError ? <Problem>{errorText(outbox.error)}</Problem> : null}
      {outbox.isPending ? <Muted>Loading...</Muted> : null}
      {outbox.data ? (
        <DataTable
          highlight
          head={[
            "Queued",
            "Onboarding",
            "Step",
            "Type",
            "Action",
            "Goes to",
            "Status",
            "Attempts",
            "Error",
            "Sent",
            "",
          ]}
          rows={outbox.data.map((a) => ({
            key: a.action_id,
            mock: a.mock !== null,
            cells: [
              when(a.created_at),
              a.opportunity_id,
              a.step ?? "",
              a.action_type,
              <span key="w">
                <b>{a.what ?? ""}</b> {a.mock ? <Tag title={a.mock}>mock</Tag> : null}
              </span>,
              a.goes_to ?? "",
              a.status,
              a.attempts,
              a.error ?? "",
              when(a.sent_at),
              a.status === "dead_letter" ? (
                <span key="r">
                  <ConsoleButton
                    disabled={retry.isPending}
                    onClick={() => void retryOne(a.action_id)}
                  >
                    Retry
                  </ConsoleButton>
                  <span className="text-slate-80 text-sm">{retried[a.action_id] ?? ""}</span>
                </span>
              ) : (
                ""
              ),
            ],
          }))}
        />
      ) : null}
    </div>
  );
}
