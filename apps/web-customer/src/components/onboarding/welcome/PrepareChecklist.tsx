import { useEffect, useRef, useState } from "react";
import { SectionHeading } from "./SectionHeading";

export interface PrepareDocument {
  id: string;
  title: string;
  description?: string;
  category: string;
}

export interface PrepareCategory {
  id: string;
  label: string;
  documents: PrepareDocument[];
}

interface PrepareChecklistProps {
  categories: PrepareCategory[];
}

export function PrepareChecklist({ categories }: PrepareChecklistProps) {
  const [activeId, setActiveId] = useState(categories[0]?.id ?? "");
  const activeCategory = categories.find((c) => c.id === activeId) ?? categories[0];
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);

  // Only reset the active tab if the current selection is no longer in the list.
  // Using a functional update avoids resetting on every new array reference (e.g. TanStack Query refetch).
  useEffect(() => {
    setActiveId((prev) =>
      categories.some((c) => c.id === prev) ? prev : (categories[0]?.id ?? ""),
    );
  }, [categories]);

  if (!categories.length) return null;

  function handleTabKeyDown(e: React.KeyboardEvent, index: number) {
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const next = (index + 1) % categories.length;
      setActiveId(categories[next].id);
      tabRefs.current[next]?.focus();
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      const prev = (index - 1 + categories.length) % categories.length;
      setActiveId(categories[prev].id);
      tabRefs.current[prev]?.focus();
    }
  }

  return (
    <section className="bg-prepare-gradient px-[136px] py-[80px]">
      <SectionHeading
        title="How to Prepare"
        subtitle="These documents are tailored to your practice. Browse by category to see what's needed, view examples, and get answers."
      />

      {/* Category tab filter */}
      <div className="mt-8 flex flex-col">
        <div role="tablist" aria-label="Document categories" className="flex items-end">
          {categories.map((cat, i) => {
            const isActive = cat.id === activeId;
            return (
              <div key={cat.id} className="relative flex flex-col">
                <button
                  ref={(el) => {
                    tabRefs.current[i] = el;
                  }}
                  role="tab"
                  id={`tab-${cat.id}`}
                  aria-selected={isActive}
                  aria-controls="tab-panel"
                  tabIndex={isActive ? 0 : -1}
                  onClick={() => setActiveId(cat.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, i)}
                  className={[
                    "inline-flex cursor-pointer items-center justify-center bg-transparent px-6 py-3",
                    "text-primary text-sm font-medium transition-colors duration-150",
                    "hover:bg-primary-light focus-visible:outline-none focus-visible:ring-2",
                    "focus-visible:ring-primary focus-visible:ring-offset-2",
                    isActive ? "shadow-[0_0_8px_rgba(24,58,97,0.24)]" : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                >
                  {cat.label}
                </button>
                {/* Active tab underline */}
                {isActive && (
                  <div
                    aria-hidden="true"
                    className="bg-primary absolute bottom-0 left-0 right-0 h-1"
                  />
                )}
              </div>
            );
          })}
        </div>
        {/* Full-width separator */}
        <div className="border-border-light border-b" />
      </div>

      {/* Document cards */}
      <div
        role="tabpanel"
        id="tab-panel"
        aria-labelledby={`tab-${activeId}`}
        tabIndex={0}
        className="mt-8 grid grid-cols-4 gap-8 focus-visible:outline-none"
      >
        {activeCategory?.documents.map((doc) => (
          <DocumentCard key={doc.id} document={doc} />
        ))}
        {/* Fill empty slots to maintain grid shape */}
        {activeCategory && activeCategory.documents.length === 0 && (
          <p className="text-text-secondary col-span-4 py-8 text-center text-sm">
            No documents required for this category.
          </p>
        )}
      </div>
    </section>
  );
}

function DocumentCard({ document: doc }: { document: PrepareDocument }) {
  return (
    <div className="border-border-light bg-surface rounded-card flex min-h-[386px] flex-col gap-5 border p-6">
      {/* Icon placeholder */}
      <div className="bg-surface-header flex h-12 w-12 items-center justify-center rounded-full">
        <DocumentIcon />
      </div>

      {/* Content */}
      <div className="flex flex-col gap-2">
        <p className="text-slate text-base font-semibold">{doc.title}</p>
        {doc.description && <p className="text-text-secondary text-sm">{doc.description}</p>}
      </div>
    </div>
  );
}

function DocumentIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-primary shrink-0"
    >
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <polyline points="14 2 14 8 20 8" />
    </svg>
  );
}
