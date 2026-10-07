import type { DragEvent, ChangeEvent, KeyboardEvent } from "react";
import { useRef, useState } from "react";

type UploadStatus = "idle" | "uploading" | "accepted" | "rejected";

interface FileUploadZoneProps {
  acceptedTypes: string[];
  onFilesSelected: (files: File[]) => void;
  status?: UploadStatus;
  fileName?: string;
  progress?: number;
  documentTitle?: string;
  exampleLinkLabel?: string;
  onExampleClick?: () => void;
  onSaveAndExit?: () => void;
  onContinue?: () => void;
}

export function FileUploadZone({
  acceptedTypes,
  onFilesSelected,
  status = "idle",
  fileName,
  progress = 0,
  documentTitle,
  exampleLinkLabel,
  onExampleClick,
  onSaveAndExit,
  onContinue,
}: FileUploadZoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [isDragOver, setIsDragOver] = useState(false);

  function filterByType(files: File[]): File[] {
    if (!acceptedTypes.length) return files;
    return files.filter((f) => {
      const name = f.name.toLowerCase();
      return acceptedTypes.some((t) => name.endsWith(t.toLowerCase().replace(/^\*/, "")));
    });
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setIsDragOver(false);
    const filtered = filterByType(Array.from(e.dataTransfer.files));
    if (filtered.length) onFilesSelected(filtered);
  }

  function handleChange(e: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files ?? []);
    if (files.length) onFilesSelected(files);
    // Reset so re-selecting the same file always fires onChange
    if (inputRef.current) inputRef.current.value = "";
  }

  function handleKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      inputRef.current?.click();
    }
  }

  return (
    <div className="rounded-card border-border/50 bg-surface flex flex-col gap-5 border p-4">
      {/* Document title row */}
      {documentTitle && (
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-center gap-2">
            <DocumentIcon />
            <span className="text-slate text-base font-medium">{documentTitle}</span>
          </div>
          {exampleLinkLabel && (
            <button
              type="button"
              onClick={onExampleClick}
              className="text-primary shrink-0 text-sm underline underline-offset-2"
            >
              {exampleLinkLabel}
            </button>
          )}
        </div>
      )}

      {/* Upload zone */}
      {status === "idle" && (
        <div
          role="button"
          tabIndex={0}
          aria-label="Upload documents — click or drag and drop"
          onDrop={handleDrop}
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragOver(true);
          }}
          onDragLeave={() => setIsDragOver(false)}
          onClick={() => inputRef.current?.click()}
          onKeyDown={handleKeyDown}
          className={[
            "rounded-card flex flex-col items-center justify-center gap-4 p-8",
            "cursor-pointer transition-colors duration-150",
            isDragOver ? "bg-surface-accent" : "bg-primary-light",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          <div className="bg-surface flex h-12 w-12 items-center justify-center rounded-full shadow-sm">
            <PlusIcon />
          </div>
          <p className="text-slate text-center text-sm font-semibold">
            Drag and drop your documents, or ask Mack for assistance.
          </p>
          <p className="text-text-secondary text-xs">Accepted: {acceptedTypes.join(", ")}</p>
          <input
            ref={inputRef}
            type="file"
            accept={acceptedTypes.join(",")}
            multiple
            className="sr-only"
            onChange={handleChange}
          />
        </div>
      )}

      {status === "uploading" && (
        <div className="rounded-card bg-primary-light flex flex-col gap-3 p-6">
          <div className="flex items-center justify-between">
            <span className="text-slate text-sm font-semibold">Document Uploading</span>
            <span className="text-text-secondary text-xs">{Math.round(progress)}%</span>
          </div>
          <div className="bg-border h-1.5 w-full overflow-hidden rounded-full">
            <div
              className="bg-primary h-full rounded-full transition-all duration-300"
              style={{ width: `${Math.min(100, Math.max(0, progress))}%` }}
            />
          </div>
          {fileName && <p className="text-text-secondary text-sm">{fileName}</p>}
        </div>
      )}

      {status === "accepted" && (
        <div className="rounded-card bg-success-bg flex items-center gap-3 p-4">
          <CheckCircleIcon />
          <div className="flex flex-col">
            {fileName && <span className="text-text-primary text-sm font-medium">{fileName}</span>}
            <span className="text-success-text text-sm">Uploaded successfully</span>
          </div>
        </div>
      )}

      {status === "rejected" && (
        <div className="rounded-card bg-error-bg flex items-center gap-3 p-4">
          <XCircleIcon />
          <div className="flex flex-col">
            {fileName && <span className="text-text-primary text-sm font-medium">{fileName}</span>}
            <span className="text-error-text text-sm">
              Upload failed. Please check the file and try again.
            </span>
          </div>
        </div>
      )}

      {(onSaveAndExit || onContinue) && (
        <div className="flex items-center justify-end gap-3">
          {onSaveAndExit && (
            <button
              type="button"
              onClick={onSaveAndExit}
              className="rounded-button border-primary bg-surface text-primary hover:bg-primary-light border px-6 py-2 text-sm font-medium transition-colors duration-150"
            >
              Save and Exit
            </button>
          )}
          {onContinue && (
            <button
              type="button"
              onClick={onContinue}
              className="rounded-button bg-cta text-cta-text hover:bg-cta-hover px-6 py-2 text-sm font-medium transition-colors duration-150"
            >
              Continue to Review and Sign
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function PlusIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-primary"
    >
      <line x1="12" y1="5" x2="12" y2="19" />
      <line x1="5" y1="12" x2="19" y2="12" />
    </svg>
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

function CheckCircleIcon() {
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
      className="text-success shrink-0"
    >
      <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
      <polyline points="22 4 12 14.01 9 11.01" />
    </svg>
  );
}

function XCircleIcon() {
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
      className="text-error shrink-0"
    >
      <circle cx="12" cy="12" r="10" />
      <line x1="15" y1="9" x2="9" y2="15" />
      <line x1="9" y1="9" x2="15" y2="15" />
    </svg>
  );
}
