import type { StaffNotification, StaffRole } from "@mckesson/api-types";
import {
  ButtonLink,
  NotificationCard,
  NotificationsPanel,
  SegmentedControl,
  TextButton,
  type HeaderNotifications,
} from "@mckesson/ui";
import { useEffect, useRef, useState } from "react";
import { NOTIFICATIONS_COPY as COPY } from "../../content/queueCopy";
import { useMarkNotificationsRead, useNotifications } from "../../lib/queueApi";
import { isoDate } from "../queue/format";

// The header bell and its panel (Figma "UI – Dashboard" Notifications, 2237:40668), as the
// AppHeader's `notifications`: the newest notifications for the dashboard's role, unread first,
// each with the case's next action. Opening one marks it read; "Mark all as read" clears the badge.

function when(iso: string): string {
  const hours = (Date.now() - Date.parse(iso)) / 36e5;
  return hours < 24 * 7 ? COPY.ago(hours) : isoDate(iso);
}

export function useHeaderNotifications(role: StaffRole | null): HeaderNotifications {
  const [open, setOpen] = useState(false);
  const [show, setShow] = useState<"all" | "unread">("all");
  // The page's role only decides whether there is a bell; the list is the same whichever it is.
  const query = useNotifications(role !== null);
  const markRead = useMarkNotificationsRead();
  const bell = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);

  const close = (restoreFocus = true) => {
    setOpen(false);
    if (restoreFocus) bell.current?.focus();
  };

  useEffect(() => {
    if (!open) return;
    closeButton.current?.focus(); // into the panel, so its controls come next
    const onPointer = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!panel.current?.contains(t) && !bell.current?.contains(t)) setOpen(false);
    };
    document.addEventListener("mousedown", onPointer);
    return () => document.removeEventListener("mousedown", onPointer);
  }, [open]);

  const items = query.data?.items ?? [];
  const unread = query.data?.unread ?? 0;
  const unreadItems = items.filter((n) => !n.read);
  const readItems = items.filter((n) => n.read);

  const card = (n: StaffNotification) => (
    <NotificationCard
      key={n.id}
      unread={!n.read}
      time={when(n.createdAt)}
      action={
        <ButtonLink
          variant="tertiary"
          to="/internal/cases/$caseId"
          params={{ caseId: n.caseId }}
          onClick={() => {
            if (!n.read) markRead.mutate([n.id]);
            close(false); // the link takes the user to the case
          }}
        >
          {n.actionLabel}
        </ButtonLink>
      }
    >
      {n.text}
    </NotificationCard>
  );

  const sections = [
    unreadItems.length > 0 && {
      label: COPY.unreadSection,
      action: (
        <TextButton
          disabled={markRead.isPending}
          onClick={() => markRead.mutate(unreadItems.map((n) => n.id))}
        >
          {COPY.markAllRead}
        </TextButton>
      ),
      children: unreadItems.map(card),
    },
    show === "all" &&
      readItems.length > 0 && { label: COPY.readSection, children: readItems.map(card) },
  ].filter((s): s is Exclude<typeof s, false> => !!s);

  return {
    label: COPY.button(unread),
    unread,
    expanded: open,
    buttonRef: bell,
    onClick: () => setOpen((o) => !o),
    panel: (
      <div
        ref={panel}
        // Escape closes the panel only when the key is pressed inside it: a drawer or a note
        // open on top handles its own Escape. Tabbing out of the panel closes it too.
        onKeyDown={(e) => {
          if (e.key !== "Escape") return;
          e.stopPropagation();
          close();
        }}
        onBlur={(e) => {
          const next = e.relatedTarget as Node | null;
          if (next && !e.currentTarget.contains(next) && !bell.current?.contains(next))
            close(false);
        }}
      >
        <NotificationsPanel
          title={COPY.title}
          closeLabel={COPY.close}
          onClose={() => close()}
          closeRef={closeButton}
          filter={
            <SegmentedControl
              label={COPY.show}
              value={show}
              onChange={setShow}
              options={[
                { value: "all", label: COPY.all },
                { value: "unread", label: `${COPY.unread} (${unread})` },
              ]}
            />
          }
          sections={sections}
          empty={
            <p role="status" className="m-0 text-sm leading-6">
              {query.isError ? COPY.loadFailed : show === "unread" ? COPY.caughtUp : COPY.empty}
            </p>
          }
        />
        {markRead.isError && (
          <p role="alert" className="m-0 px-6 pb-4 text-sm leading-6">
            {COPY.markFailed}
          </p>
        )}
      </div>
    ),
  };
}
