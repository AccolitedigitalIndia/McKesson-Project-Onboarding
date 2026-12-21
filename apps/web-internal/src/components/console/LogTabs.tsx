import { ErrorIcon, Modal } from "@mckesson/ui";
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
  when24,
} from "./consoleParts";

/** An error as an icon; clicking it opens the error text in a popup. */
function ErrorPopup({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        aria-label="Show the error"
        title="Show the error"
        onClick={() => setOpen(true)}
        className="text-error-text inline-flex cursor-pointer"
      >
        <ErrorIcon size={20} />
      </button>
      {open ? (
        <Modal open onClose={() => setOpen(false)} title="Error">
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap font-mono text-xs">{text}</pre>
          <div className="mt-3">
            <ConsoleButton onClick={() => setOpen(false)}>Close</ConsoleButton>
          </div>
        </Modal>
      ) : null}
    </>
  );
}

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
          head={["Received", "Event", "Action", "Status", "Error"]}
          rows={inbox.data.map((i) => ({
            key: i.inbox_uid,
            cells: [
              <span key="r" className="whitespace-nowrap text-xs">
                {when24(i.received_at)}
              </span>,
              <EventTag key="e" type={i.event_type} />,
              i.action_codes.length > 0 ? (
                <span key="a" className="text-xs" title={i.actions.join("\n")}>
                  {i.action_codes.join(", ")}
                </span>
              ) : (
                <span key="a" className="text-slate-80 text-xs">
                  none (recorded only)
                </span>
              ),
              i.status,
              i.last_error ? <ErrorPopup key="x" text={i.last_error} /> : "",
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
  // A hard limit, as in the Inbox: only the chosen onboarding's actions, never all of them.
  const outbox = useOutbox(selectedId || null);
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
        <OnlyThis
          checked
          onChange={() => undefined}
          disabled
          title="Fixed: the Outbox shows only the selected case's actions"
        />
      </div>
      {!selectedId ? <Muted>Pick a workflow in the Workflows tab.</Muted> : null}
      {selectedId && outbox.isError ? <Problem>{errorText(outbox.error)}</Problem> : null}
      {selectedId && outbox.isPending ? <Muted>Loading...</Muted> : null}
      {selectedId && outbox.data ? (
        <DataTable
          highlight
          head={["Queued", "Step", "Type", "Action", "Goes to", "Status", "Error", "Sent", ""]}
          rows={outbox.data.map((a) => ({
            key: a.action_id,
            mock: a.mock !== null,
            cells: [
              <span key="q" className="whitespace-nowrap text-xs">
                {when24(a.created_at)}
              </span>,
              a.step ?? "",
              a.action_type,
              <span key="w">
                <b>{a.what ?? ""}</b> {a.mock ? <Tag title={a.mock}>mock</Tag> : null}
              </span>,
              a.goes_to ?? "",
              a.status,
              a.error ? <ErrorPopup key="x" text={a.error} /> : "",
              <span key="s" className="whitespace-nowrap text-xs">
                {when24(a.sent_at)}
              </span>,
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
