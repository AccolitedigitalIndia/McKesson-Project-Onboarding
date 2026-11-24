import { DEV_LINK } from "../../content/signinCopy";

// LOCAL DEV ONLY: the mock gateway sends no email, so it hands back the link
// the email would carry. The server only returns it in local development.
export function DevLinkNote({ href }: { href: string | null | undefined }) {
  if (!href || !import.meta.env.DEV) return null;
  let safe: string | null = null;
  try {
    const url = new URL(href);
    safe = url.origin === window.location.origin ? url.toString() : null;
  } catch {
    safe = null;
  }
  if (!safe) return null;
  return (
    <div className="border-warning bg-warning-bg text-warning-text flex flex-col gap-1 rounded-lg border px-3 py-2 text-xs">
      <p>{DEV_LINK.label}</p>
      <a href={safe} className="font-medium underline">
        {DEV_LINK.open}
      </a>
    </div>
  );
}
