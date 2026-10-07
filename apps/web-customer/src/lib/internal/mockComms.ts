// In-memory store of mock communications between McKesson team and customers.
// PoC scope (M1.6): seed entries plus an append() mutator that persists for
// the lifetime of the SPA session. No backend; refreshing the page wipes
// any added notes. Real implementation lands alongside a future /comms
// endpoint and a useComms TanStack Query hook.

export type CommChannel = "email" | "chat" | "note" | "phone";
export type CommRole = "mckesson" | "customer";

export interface CommEntry {
  id: string;
  customerId: string;
  author: string;
  role: CommRole;
  channel: CommChannel;
  body: string;
  /** ISO-8601 instant. Sortable; rendered with formatDateTime in CommLog. */
  sentAt: string;
}

export const CHANNEL_LABELS: Record<CommChannel, string> = {
  email: "Email",
  chat: "Chat",
  note: "Internal note",
  phone: "Phone",
};

const SEED: CommEntry[] = [
  {
    id: "comm-patel-1",
    customerId: "cust-patel-ophthalmology",
    author: "Tiffany Ritz",
    role: "mckesson",
    channel: "email",
    body: "Hi Dr. Patel — sent over the requirements config draft for your review. Let me know if any of the controlled-substance line items need adjustment.",
    sentAt: "2026-04-08T15:22:00Z",
  },
  {
    id: "comm-patel-2",
    customerId: "cust-patel-ophthalmology",
    author: "Amit Patel",
    role: "customer",
    channel: "email",
    body: "Got it, thanks. I'll loop in our compliance lead and respond by Thursday.",
    sentAt: "2026-04-08T18:05:00Z",
  },
  {
    id: "comm-patel-3",
    customerId: "cust-patel-ophthalmology",
    author: "Tiffany Ritz",
    role: "mckesson",
    channel: "note",
    body: "Customer mentioned compliance lead review — flagging for SLA tracking.",
    sentAt: "2026-04-09T09:10:00Z",
  },
  {
    id: "comm-patel-4",
    customerId: "cust-patel-ophthalmology",
    author: "Amit Patel",
    role: "customer",
    channel: "chat",
    body: "Quick question on the W-9 — should this be in the entity name or the DBA?",
    sentAt: "2026-04-09T11:50:00Z",
  },
  {
    id: "comm-patel-5",
    customerId: "cust-patel-ophthalmology",
    author: "Tiffany Ritz",
    role: "mckesson",
    channel: "chat",
    body: "Use the legal entity name (Patel Retina Specialists, LLC). DBA goes on the trade-name section only.",
    sentAt: "2026-04-09T11:54:00Z",
  },
  {
    id: "comm-midwest-1",
    customerId: "cust-midwest-health-alliance",
    author: "Marcus Dean",
    role: "mckesson",
    channel: "email",
    body: "Following up on the controlled-substance attestation — any blockers we can clear from our side?",
    sentAt: "2026-04-12T10:00:00Z",
  },
  {
    id: "comm-midwest-2",
    customerId: "cust-midwest-health-alliance",
    author: "Sarah Chen",
    role: "customer",
    channel: "email",
    body: "We're waiting on legal review. Should have something by Monday.",
    sentAt: "2026-04-12T15:30:00Z",
  },
  {
    id: "comm-novamed-1",
    customerId: "cust-novamed-gpo",
    author: "Priya Iyer",
    role: "mckesson",
    channel: "note",
    body: "GPO review packet routed to compliance — awaiting sign-off on member roster.",
    sentAt: "2026-04-13T11:00:00Z",
  },
  {
    id: "comm-riverside-1",
    customerId: "cust-riverside-care",
    author: "Janet Kowalski",
    role: "mckesson",
    channel: "note",
    body: "DEA verification failed — registration on file doesn't match the ship-to address. Need a corrected DEA-224 from the customer.",
    sentAt: "2026-04-14T08:20:00Z",
  },
  {
    id: "comm-riverside-2",
    customerId: "cust-riverside-care",
    author: "Janet Kowalski",
    role: "mckesson",
    channel: "phone",
    body: "Called primary contact, left voicemail explaining the DEA-224 fix. Will retry tomorrow morning.",
    sentAt: "2026-04-14T13:45:00Z",
  },
  {
    id: "comm-horizon-1",
    customerId: "cust-horizon-medical-supply",
    author: "Daniel Nguyen",
    role: "mckesson",
    channel: "email",
    body: "Final contract package sent for signature. Once countersigned we can flip activation.",
    sentAt: "2026-04-15T16:00:00Z",
  },
];

const STORE: CommEntry[] = [...SEED];

export function listComms(customerId: string): CommEntry[] {
  return STORE.filter((c) => c.customerId === customerId).sort((a, b) =>
    b.sentAt.localeCompare(a.sentAt),
  );
}

export function appendNote(customerId: string, body: string, author: string): CommEntry {
  const entry: CommEntry = {
    id: `comm-${customerId}-${Date.now()}`,
    customerId,
    author,
    role: "mckesson",
    channel: "note",
    body,
    sentAt: new Date().toISOString(),
  };
  STORE.unshift(entry);
  return entry;
}

// Test helper. Resets STORE to the seed state; only used by tests so the
// in-memory mutator doesn't leak between cases.
export function __resetCommsForTests(): void {
  STORE.length = 0;
  STORE.push(...SEED);
}
