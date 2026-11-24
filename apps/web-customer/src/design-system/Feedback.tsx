import type { ReactNode } from "react";

// Error banner (Figma 1:982 "alert"): Error Red · 10 panel, 12px corners,
// circle-exclamation icon, an optional 12/16 semibold title and 12/16 text.
//   <Alert title="That code isn't right">Check the most recent email…</Alert>
// Without a title the text sits next to the icon.
export function Alert({
  id,
  title,
  children,
}: {
  id?: string;
  title?: string;
  children: ReactNode;
}) {
  const icon = (
    <span aria-hidden="true" className="flex size-4 shrink-0 items-center justify-center">
      <img
        src="/images/icon-circle-exclamation.svg"
        alt=""
        width={17}
        height={17}
        className="size-[11.33px]"
      />
    </span>
  );
  return (
    <div
      id={id}
      role="alert"
      className="bg-error-red-10 text-navy-100 type-body-s flex flex-col gap-3 rounded-xl px-5 py-4"
    >
      {title ? (
        <>
          <p className="flex items-center gap-1 font-semibold">
            {icon}
            {title}
          </p>
          <p>{children}</p>
        </>
      ) : (
        <p className="flex items-start gap-1">
          {icon}
          <span>{children}</span>
        </p>
      )}
    </div>
  );
}

// A neutral update announced politely ("We've sent a new code.").
export function StatusMessage({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="text-navy-100 type-body-m">
      {children}
    </p>
  );
}

// Thin rule between sections of a card (Figma 1:2087: 0.5px, Navy · 20).
export function Divider() {
  return <hr className="bg-divider h-[0.5px] w-full rounded-[20px] border-0" />;
}
