interface Contract {
  id: string;
  title: string;
  canSign: boolean;
  blockReason?: string;
}

interface ContractCardProps {
  contract: Contract;
  signed: boolean;
  isActive: boolean;
  signerName: string;
  today: string;
  onStartSigning: (id: string) => void;
}

export function ContractCard({
  contract,
  signed,
  isActive,
  signerName,
  today,
  onStartSigning,
}: ContractCardProps) {
  return (
    <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm">
      <div className="flex items-start justify-between gap-4">
        <h3 className="text-base font-semibold text-gray-900">{contract.title}</h3>
        <StatusBadge signed={signed} isActive={isActive} canSign={contract.canSign} />
      </div>

      {!contract.canSign && contract.blockReason && (
        <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3">
          <p className="text-sm text-amber-800">{contract.blockReason}</p>
        </div>
      )}

      {contract.canSign && signed && (
        <div className="mt-4 flex items-center gap-3 text-sm text-gray-600">
          <CheckCircleIcon />
          <span>
            Signed by <strong>{signerName}</strong> on {today}
          </span>
        </div>
      )}

      {contract.canSign && isActive && !signed && (
        <p className="mt-4 text-sm italic text-gray-400">Signing in progress…</p>
      )}

      {contract.canSign && !signed && !isActive && (
        <div className="mt-4">
          <button
            type="button"
            onClick={() => onStartSigning(contract.id)}
            className="bg-cta hover:bg-cta-hover rounded-full px-5 py-2 text-sm font-semibold text-white transition-colors"
          >
            Start Signing
          </button>
        </div>
      )}
    </div>
  );
}

function StatusBadge({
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
      <span className="shrink-0 rounded-full border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-700">
        Blocked
      </span>
    );
  }
  if (signed) {
    return (
      <span className="shrink-0 rounded-full border border-green-300 bg-green-50 px-3 py-1 text-xs font-semibold text-green-700">
        Signed
      </span>
    );
  }
  if (isActive) {
    return (
      <span className="shrink-0 rounded-full border border-blue-300 bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700">
        Signing…
      </span>
    );
  }
  return (
    <span className="shrink-0 rounded-full border border-orange-300 bg-orange-50 px-3 py-1 text-xs font-semibold text-orange-700">
      Action Required
    </span>
  );
}

function CheckCircleIcon() {
  return (
    <svg
      aria-hidden="true"
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="shrink-0 text-green-600"
    >
      <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
      <polyline points="22 4 12 14.01 9 11.01" />
    </svg>
  );
}
