interface SkeletonProps {
  className?: string;
  width?: string;
  height?: string;
}

export function Skeleton({ className = "", width, height }: SkeletonProps) {
  return (
    <div
      className={["bg-surface-muted animate-pulse rounded", className].filter(Boolean).join(" ")}
      style={{ width, height }}
      aria-hidden="true"
    />
  );
}

interface SkeletonTextProps {
  lines?: number;
  className?: string;
}

export function SkeletonText({ lines = 3, className = "" }: SkeletonTextProps) {
  return (
    <div
      className={["flex flex-col gap-2", className].filter(Boolean).join(" ")}
      aria-hidden="true"
    >
      {Array.from({ length: lines }).map((_, i) => (
        <Skeleton
          key={i}
          height="1rem"
          className={i === lines - 1 && lines > 1 ? "w-3/4" : "w-full"}
        />
      ))}
    </div>
  );
}

export function SkeletonDetailRow() {
  return (
    <div className="flex items-center justify-between px-6 py-4" aria-hidden="true">
      <Skeleton width="30%" height="0.875rem" />
      <Skeleton width="40%" height="0.875rem" />
    </div>
  );
}

export function SkeletonCard({ rows = 4 }: { rows?: number }) {
  return (
    <div
      className="rounded-card border-border bg-surface overflow-hidden border"
      aria-hidden="true"
    >
      <div className="bg-surface-header px-6 py-4">
        <Skeleton width="45%" height="1rem" />
      </div>
      <div className="divide-border divide-y">
        {Array.from({ length: rows }).map((_, i) => (
          <SkeletonDetailRow key={i} />
        ))}
      </div>
    </div>
  );
}
