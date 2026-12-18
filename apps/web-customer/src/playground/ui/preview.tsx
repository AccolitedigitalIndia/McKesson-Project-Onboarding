// Preview of an uploaded document. A file the person just chose shows as it is (image or PDF).
// A file that was already on record has no bytes here, so it shows as a sample page that names
// the document. Used wherever a document is listed: its card, a review, the status list.

import { useState } from "react";
import { SidePanel, cx, DocGlyph, FOCUS } from "./common";

const FILES = new Map<string, { url: string; type: string; size: number }>();

/** Keep the chosen file so its preview can show it. */
export function rememberFile(fileName: string, file: File) {
  const old = FILES.get(fileName);
  if (old) URL.revokeObjectURL(old.url);
  FILES.set(fileName, { url: URL.createObjectURL(file), type: file.type, size: file.size });
}

function sizeText(bytes: number): string {
  return bytes >= 1024 * 1024
    ? `${(bytes / (1024 * 1024)).toFixed(1)} MB`
    : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

const nameSeed = (name: string) => [...name].reduce((a, c) => a + c.charCodeAt(0), 0);
/** A file already on record has no bytes here, so its page count is a steady sample figure. */
const samplePages = (name: string) => (nameSeed(name) % 4) + 1;

/** "PDF, 2 pages, 180 KB": the kind of file, then its size, so no one opens it blind. */
export function fileMeta(fileName: string): string {
  const kind = (fileName.split(".").pop() ?? "file").toUpperCase();
  const file = FILES.get(fileName);
  if (file) return `${kind}, ${sizeText(file.size)}`;
  const pages = samplePages(fileName);
  return `${kind}, ${pages} ${pages === 1 ? "page" : "pages"}, ${sizeText(((nameSeed(fileName) % 9) + 2) * 38 * 1024)}`;
}

function SamplePage({
  title,
  fileName,
  page,
  pages,
}: {
  title: string;
  fileName: string;
  page: number;
  pages: number;
}) {
  return (
    <div
      role="img"
      aria-label={`Sample page ${page} of ${pages} of ${title}`}
      className="border-border-default mx-auto flex aspect-[8.5/11] w-full max-w-sm flex-col gap-3 rounded border bg-white p-6 shadow-[0_2px_8px_rgba(20,51,89,0.12)]"
    >
      {page === 1 ? (
        <>
          <p className="type-body-s text-content-muted">{fileName}</p>
          <p className="text-content-brand text-lg font-semibold leading-tight">{title}</p>
        </>
      ) : (
        <p className="type-body-s text-content-muted">{title}, continued</p>
      )}
      <div className="mt-2 flex flex-col gap-2" aria-hidden="true">
        {[100, 92, 96, 70, 100, 88, 94, 60, 98, 84].map((w, i) => (
          <span
            key={i}
            className="h-2 rounded-full bg-[#dbe6ee]"
            style={{ width: `${Math.max(40, w - ((page * 7 + i * 3) % 18))}%` }}
          />
        ))}
      </div>
      <p className="type-body-s text-content-muted mt-auto text-center">
        Page {page} of {pages}
      </p>
    </div>
  );
}

export function DocPreview({
  title,
  fileName,
  open,
  onClose,
}: {
  title: string;
  fileName: string;
  open: boolean;
  onClose: () => void;
}) {
  const file = FILES.get(fileName);
  return (
    <SidePanel open={open} onClose={onClose} title={title}>
      <div className="flex flex-col gap-4">
        <p className="type-body-m text-mck-navy-80 flex items-center gap-2">
          <DocGlyph /> <span className="break-all">{fileName}</span>
        </p>
        {file?.type.startsWith("image/") ? (
          <img src={file.url} alt={`Preview of ${title}`} className="w-full rounded border" />
        ) : file?.type === "application/pdf" ? (
          <iframe
            src={file.url}
            title={`Preview of ${title}`}
            className="h-[70vh] w-full rounded border"
          />
        ) : (
          <div className="flex flex-col gap-4">
            <p className="type-body-s text-content-muted">
              {fileMeta(fileName)}. Scroll to see every page.
            </p>
            {Array.from({ length: samplePages(fileName) }, (_, n) => (
              <SamplePage
                key={n}
                title={title}
                fileName={fileName}
                page={n + 1}
                pages={samplePages(fileName)}
              />
            ))}
          </div>
        )}
      </div>
    </SidePanel>
  );
}

/** A "Preview" link that opens the document beside the page. */
export function PreviewButton({
  title,
  fileName,
  className,
}: {
  title: string;
  fileName: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
        className={cx(
          "text-content-link type-body-m inline-flex min-h-11 cursor-pointer items-center font-medium underline underline-offset-4",
          FOCUS,
          className,
        )}
      >
        Preview<span className="sr-only"> {title}</span>
        <span className="text-content-muted type-body-s ml-2 font-normal no-underline">
          ({fileMeta(fileName)})
        </span>
      </button>
      {open && (
        <DocPreview title={title} fileName={fileName} open={open} onClose={() => setOpen(false)} />
      )}
    </>
  );
}
