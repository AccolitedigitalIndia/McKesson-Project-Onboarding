// The portal as one role would meet it. Same shell and components for every role:
// only the visible steps and tasks change. Steps that are not this role's are dimmed, not removed.

import { useEffect, useRef, useState, type CSSProperties } from "react";
import { AppHeader, Button, Modal } from "@onboard/ui";
import { CUSTOMER, notificationsFor } from "../data/journey";
import { usePlayground } from "../state";
import { PERSONAS } from "../data/personas";
import { PREP_SECTIONS } from "../data/sections";
import { ownerOfPage } from "./owners";
import type { AppNotification, PortalRoute } from "../types";
import {
  BackLink,
  FOCUS,
  LinkButton,
  PortalUiContext,
  SidePanel,
  SpecialistModal,
  cx,
  Avatar,
  useMedia,
} from "../ui/common";
import { Tabs, panelId, tabId } from "../ui/Tabs";
import { Sign } from "./Sign";
import { MyStatus, TeamStatus } from "./TeamPage";
import { MyReview, MyTasks, SectionView, TaskDetail } from "./Tasks";
import { Welcome } from "./Welcome";
import { Wizard } from "./Wizard";

/** The Track page is being designed by someone else. Every role sees this for now. */
function TrackPlaceholder() {
  return (
    <div className="border-mck-gray-60 bg-surface-subtle flex min-h-[24rem] flex-col items-center justify-center gap-6 rounded-3xl border-2 border-dashed p-10 text-center">
      <p
        aria-hidden="true"
        className="text-mck-gray-60 text-[clamp(5rem,18vw,11rem)] font-black leading-none tracking-widest"
      >
        FPO
      </p>
      <h1 className="type-h4 text-content-brand">Mehz creating this page</h1>
      <p className="type-body-m text-mck-navy-80">For placement only. Track is not designed yet.</p>
    </div>
  );
}

export function PortalView() {
  const { s, persona, role, go, goStep, saveAndExit, markRead, markAllRead } = usePlayground();
  const [notifOpen, setNotifOpen] = useState(false);
  const [tab, setTab] = useState("all");
  const [specialist, setSpecialist] = useState(false);
  const [saved, setSaved] = useState(false);
  const [confirmExit, setConfirmExit] = useState(false);
  const keepWorking = useRef<HTMLButtonElement>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [signedOut, setSignedOut] = useState(false);
  const signInBtn = useRef<HTMLButtonElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  // On phones the account lives in the menu, not the header.
  const isPhone = useMedia("(max-width: 767px)");
  const closeSaved = useRef<HTMLButtonElement>(null);
  const first = useRef(true);
  const routeKey = JSON.stringify(s.route) + role;

  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    const h = document.querySelector<HTMLElement>("#portal-main h1");
    if (h) {
      h.tabIndex = -1;
      h.focus({ preventScroll: false });
    }
  }, [routeKey]);

  // The phone menu closes when the page changes, and on Escape (focus goes back to its button).
  useEffect(() => setMenuOpen(false), [routeKey]);
  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMenuOpen(false);
        menuButton.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [menuOpen]);

  function signOut() {
    setMenuOpen(false);
    setSignedOut(true);
  }

  // When a teammate sends their work in, Dr. Patel is told and can go review it.
  const submitted: AppNotification[] =
    role === "primary"
      ? PERSONAS.filter((p) => p.id !== "primary" && s.done[`review-${p.id}`]).map((p) => {
          const who = s.contacts.find((c) => c.name === p.name);
          const parts = PREP_SECTIONS.filter((sec) =>
            sec.pages.some((pid) => who && ownerOfPage(s, pid)?.id === who.id),
          ).map((sec) => sec.title);
          const list =
            parts.length > 1
              ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`
              : parts[0];
          return {
            id: `sub-${p.id}`,
            roles: ["primary"],
            text: list
              ? `${p.name} submitted ${list}. Please review.`
              : `${p.name} submitted their work. Please review.`,
            time: "Just now",
            step: "status",
            route: { name: "team" },
            action: "Review their work",
          } as AppNotification;
        })
      : [];
  const notes = [...submitted, ...notificationsFor(role)];
  const unread = notes.filter((n) => !s.readNotifs.includes(n.id));
  const shown = tab === "unread" ? unread : notes;

  function exit() {
    if (role === "primary") saveAndExit(s.route.name === "wizard" ? s.route.page : s.lastPage);
    else go({ name: "tasks" });
    setSaved(true);
  }

  const r = s.route;
  const primary = role === "primary";
  const back: { label: string; to: PortalRoute } | null =
    primary && r.name === "sign"
      ? { label: "Back to review", to: { name: "wizard", page: "review" } }
      : null;
  const navItems: { label: string; active: boolean; to: PortalRoute }[] = [
    {
      label: "Onboarding",
      active: ["wizard", "sign", "tasks", "task", "section", "myreview"].includes(r.name),
      to: primary ? { name: "wizard", page: s.started ? s.lastPage : "team" } : { name: "tasks" },
    },
    {
      label: primary ? "Team status" : "My progress",
      active: r.name === "team",
      to: { name: "team" } as PortalRoute,
    },
    { label: "Track", active: r.name === "status", to: { name: "status" } },
  ];
  const NavList = () => (
    <ul className="flex items-stretch gap-2 max-md:h-14">
      {navItems.map((n) => (
        <li key={n.label} className="flex">
          <button
            type="button"
            aria-current={n.active ? "page" : undefined}
            onClick={() => go(n.to)}
            className={cx(
              // The underline sits under the words only, not the whole padded button.
              "relative flex min-h-11 cursor-pointer items-center px-3 text-[15px] underline-offset-[10px] transition-colors",
              n.active
                ? "font-semibold text-white underline decoration-white decoration-[3px]"
                : "font-medium text-white/80 hover:text-white hover:underline hover:decoration-white/40 hover:decoration-[3px]",
              FOCUS,
            )}
          >
            {n.label}
          </button>
        </li>
      ))}
    </ul>
  );
  let screen;
  switch (r.name) {
    case "welcome":
      screen = <Welcome />;
      break;
    case "wizard":
      screen = <Wizard pageId={r.page} />;
      break;
    case "tasks":
      screen = <MyTasks />;
      break;
    case "team":
      screen = primary ? <TeamStatus /> : <MyStatus />;
      break;
    case "myreview":
      screen = <MyReview />;
      break;
    case "section":
      screen = <SectionView id={r.id} />;
      break;
    case "task":
      screen = <TaskDetail step={r.step} />;
      break;
    case "sign":
      screen = <Sign group={r.group ?? "credit"} />;
      break;
    case "status":
      screen = <TrackPlaceholder />;
      break;
  }

  return (
    <PortalUiContext.Provider
      value={{ openSpecialist: () => setSpecialist(true), requestExit: () => setConfirmExit(true) }}
    >
      <div
        className="bg-surface-default min-h-dvh"
        aria-label={`Customer portal as ${persona.role}`}
      >
        <div
          // The shared header reads these variables, so the navy bar needs no change to it.
          style={
            {
              "--app-header-bg": "var(--color-mck-navy-100)",
              "--app-header-bell-bg": "rgba(255,255,255,0.14)",
              "--app-header-bell-fg": "#ffffff",
              "--avatar-bg": "#ffffff",
              "--avatar-fg": "var(--color-mck-navy-100)",
              "--account-name-fg": "#ffffff",
              "--account-detail-fg": "rgba(255,255,255,0.75)",
            } as CSSProperties
          }
        >
          <AppHeader
            onLogoClick={() => go({ name: "welcome" })}
            nav={
              <nav aria-label="Main" className="max-md:hidden">
                <NavList />
              </nav>
            }
            trailing={
              <button
                ref={menuButton}
                type="button"
                aria-expanded={menuOpen}
                aria-controls="mobile-menu"
                aria-label={menuOpen ? "Close menu" : "Open menu"}
                onClick={() => setMenuOpen((o) => !o)}
                className={cx(
                  "flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-full text-white hover:bg-white/15 md:hidden",
                  FOCUS,
                )}
              >
                <svg
                  viewBox="0 0 24 24"
                  className="size-6"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  aria-hidden="true"
                >
                  {menuOpen ? (
                    <path d="M6 6l12 12M18 6L6 18" />
                  ) : (
                    <path d="M4 7h16M4 12h16M4 17h16" />
                  )}
                </svg>
              </button>
            }
            logo={{ src: "/mckesson-logo-white.svg", alt: "McKesson" }}
            account={
              isPhone
                ? undefined
                : { initials: persona.initials, name: persona.name, detail: CUSTOMER.practice }
            }
            accountMenu={[{ label: "Sign out", onSelect: signOut }]}
            notifications={{
              label: `Notifications, ${unread.length} unread`,
              onClick: () => setNotifOpen(true),
            }}
          />
        </div>

        {menuOpen && (
          <nav
            id="mobile-menu"
            aria-label="Main"
            className="border-border-default bg-surface-default border-b px-4 py-2 md:hidden"
          >
            <ul className="flex flex-col">
              {navItems.map((n) => (
                <li key={n.label}>
                  <button
                    type="button"
                    aria-current={n.active ? "page" : undefined}
                    onClick={() => go(n.to)}
                    className={cx(
                      "flex min-h-12 w-full cursor-pointer items-center rounded-xl px-3 text-left text-base",
                      n.active
                        ? "text-mck-blue-100 bg-[#f2f8fc] font-semibold"
                        : "text-mck-navy-100 font-medium hover:bg-[#f2f8fc]",
                      FOCUS,
                    )}
                  >
                    {n.label}
                  </button>
                </li>
              ))}
            </ul>
            <div className="border-border-default mt-2 flex items-center gap-3 border-t px-3 pt-3">
              <Avatar initials={persona.initials} className="bg-mck-navy-100 text-white" />
              <p className="type-body-m text-mck-navy-100 min-w-0 leading-tight">
                <span className="block truncate font-semibold">{persona.name}</span>
                <span className="block truncate opacity-70">{CUSTOMER.practice}</span>
                <button
                  type="button"
                  onClick={signOut}
                  className={cx(
                    "text-mck-blue-100 mt-1 inline-flex min-h-11 cursor-pointer items-center text-sm font-medium underline underline-offset-4",
                    FOCUS,
                  )}
                >
                  Sign out
                </button>
              </p>
            </div>
          </nav>
        )}

        <main
          id="portal-main"
          className={cx(
            "flex flex-col gap-6 px-4 py-8 sm:px-6 [&_h1:focus]:outline-none",
            ["wizard", "tasks", "task", "section", "sign", "myreview"].includes(r.name)
              ? "lg:px-20"
              : "max-w-content mx-auto lg:px-8",
          )}
        >
          {back && <BackLink label={back.label} onClick={() => go(back.to)} />}
          {screen}
        </main>
      </div>

      <SidePanel open={notifOpen} onClose={() => setNotifOpen(false)} title="Notifications">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Tabs
            prefix="notif"
            label="Notification filter"
            value={tab}
            onChange={setTab}
            tabs={[
              { id: "all", label: "All" },
              { id: "unread", label: `Unread (${unread.length})` },
            ]}
          />
          <LinkButton onClick={markAllRead}>Mark all read</LinkButton>
        </div>
        <div role="tabpanel" id={panelId("notif", tab)} aria-labelledby={tabId("notif", tab)}>
          {shown.length === 0 ? (
            <p className="type-body-m text-mck-navy-80">
              {tab === "unread" ? "You are all caught up." : "No notifications yet."}
            </p>
          ) : (
            <ul className="flex flex-col gap-3">
              {shown.map((n) => {
                const isUnread = !s.readNotifs.includes(n.id);
                return (
                  <li
                    key={n.id}
                    className="border-border-default flex flex-col gap-2 rounded-2xl border p-4"
                  >
                    <p className="type-body-m text-content-brand flex items-start gap-2">
                      {isUnread && (
                        <>
                          <span
                            aria-hidden="true"
                            className="bg-mck-orange-100 mt-2 size-2 shrink-0 rounded-full"
                          />
                          <span className="sr-only">Unread. </span>
                        </>
                      )}
                      {n.text}
                    </p>
                    <p className="type-body-s text-content-muted">{n.time}</p>
                    <Button
                      variant="secondary"
                      className="self-start"
                      onClick={() => {
                        markRead(n.id);
                        setNotifOpen(false);
                        if (n.route) go(n.route);
                        else goStep(n.step);
                      }}
                    >
                      {n.action ?? "Go to this step"}
                      <span className="sr-only">: {n.text}</span>
                    </Button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </SidePanel>
      <SpecialistModal open={specialist} onClose={() => setSpecialist(false)} />
      <Modal
        open={signedOut}
        onClose={() => setSignedOut(false)}
        title="You are signed out."
        description="Your progress is saved. Sign back in any time to pick up where you left off."
        initialFocusRef={signInBtn}
      >
        <Button
          ref={signInBtn}
          fullWidth
          onClick={() => {
            setSignedOut(false);
            go({ name: "welcome" });
          }}
        >
          Sign back in
        </Button>
      </Modal>
      <Modal
        open={confirmExit}
        onClose={() => setConfirmExit(false)}
        title="Save and exit?"
        description="We keep everything you have entered. You can pick up right where you left off."
        initialFocusRef={keepWorking}
      >
        <div className="flex flex-col gap-3">
          <Button
            fullWidth
            onClick={() => {
              setConfirmExit(false);
              exit();
            }}
          >
            Save and exit
          </Button>
          <Button
            ref={keepWorking}
            fullWidth
            variant="secondary"
            onClick={() => setConfirmExit(false)}
          >
            Keep working
          </Button>
        </div>
      </Modal>
      <Modal
        open={saved}
        onClose={() => setSaved(false)}
        title="Your progress is saved."
        description="Come back any time. We will take you to the first step you have not finished."
        initialFocusRef={closeSaved}
      >
        <Button ref={closeSaved} fullWidth onClick={() => setSaved(false)}>
          OK
        </Button>
      </Modal>
    </PortalUiContext.Provider>
  );
}
