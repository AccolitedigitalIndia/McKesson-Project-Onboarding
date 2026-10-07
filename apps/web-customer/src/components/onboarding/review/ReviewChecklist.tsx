interface ReviewChecklistProps {
  contracts: { id: string; title: string; canSign: boolean }[];
  signedIds: Set<string>;
  activeContractId: string | null;
}

export function ReviewChecklist({ contracts, signedIds, activeContractId }: ReviewChecklistProps) {
  const signableCount = contracts.filter((c) => c.canSign).length;
  const pct = signableCount > 0 ? Math.round((signedIds.size / signableCount) * 100) : 0;

  const actionRequired = contracts.filter(
    (c) => c.canSign && !signedIds.has(c.id) && activeContractId !== c.id,
  ).length;
  const inProgress = contracts.filter(
    (c) => c.canSign && activeContractId === c.id && !signedIds.has(c.id),
  ).length;
  const completed = signedIds.size;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-1">
        <p className="text-sidebar-muted text-xs font-semibold uppercase tracking-widest">
          Step 3 of 3
        </p>
        <h2 className="text-sidebar-text text-2xl font-bold leading-tight">Review and Sign</h2>
        <p className="text-sidebar-muted mt-1 text-sm">
          The following documents are ready for you to review and sign.
        </p>
      </div>

      <div className="flex items-center gap-3 text-xs font-medium">
        <span className="text-sidebar-text">
          <span className="text-cta font-bold">{actionRequired}</span> Action required
        </span>
        <span className="text-sidebar-muted">·</span>
        <span className="text-sidebar-text">
          <span className="font-bold text-blue-400">{inProgress}</span> In Progress
        </span>
        <span className="text-sidebar-muted">·</span>
        <span className="text-sidebar-text">
          <span className="font-bold text-green-400">{completed}</span> Completed
        </span>
      </div>

      <div className="flex flex-col gap-1">
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/20">
          <div
            className="bg-cta h-full rounded-full transition-all duration-500"
            style={{ width: `${pct}%` }}
          />
        </div>
        <p className="text-sidebar-muted text-xs">{pct}% Complete</p>
      </div>

      <ul className="flex flex-col gap-3">
        {contracts.map((contract) => {
          const signed = signedIds.has(contract.id);
          const isActive = activeContractId === contract.id;
          return (
            <li key={contract.id} className="flex items-center gap-3">
              <ContractDot signed={signed} isActive={isActive} canSign={contract.canSign} />
              <span
                className={["text-sidebar-text text-sm font-medium", signed ? "opacity-70" : ""]
                  .filter(Boolean)
                  .join(" ")}
              >
                {contract.title}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ContractDot({
  signed,
  isActive,
  canSign,
}: {
  signed: boolean;
  isActive: boolean;
  canSign: boolean;
}) {
  if (!canSign) {
    return (
      <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border-2 border-amber-400/60 bg-amber-900/20">
        <LockIcon />
      </div>
    );
  }
  if (signed) {
    return (
      <div className="bg-cta flex h-6 w-6 shrink-0 items-center justify-center rounded-full">
        <CheckIcon />
      </div>
    );
  }
  if (isActive) {
    return <div className="border-cta h-6 w-6 shrink-0 rounded-full border-2 opacity-80" />;
  }
  return <div className="h-6 w-6 shrink-0 rounded-full border-2 border-white/30 opacity-40" />;
}

function CheckIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="12"
      height="12"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="3"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-white"
    >
      <polyline points="20 6 9 17 4 12" />
    </svg>
  );
}

function LockIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="11"
      height="11"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-amber-400"
    >
      <rect x="3" y="11" width="18" height="11" rx="2" ry="2" />
      <path d="M7 11V7a5 5 0 0 1 10 0v4" />
    </svg>
  );
}
