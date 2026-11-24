import type { ReactNode } from "react";
import { BRAND } from "../../content/signinCopy";
import { LegalLine } from "./LegalLine";
import { UnauthFooter, type UnauthFooterVariant } from "./UnauthFooter";
import { UnauthHeader } from "./UnauthHeader";

interface UnauthLayoutProps {
  children: ReactNode;
  // Legal line at the bottom of the card.
  showLegalLine?: boolean;
  // See UnauthFooter. The sign-in screen uses "notice".
  footer?: UnauthFooterVariant;
  // Soft glow behind the card (shown on most screens; the sign-in design has none).
  glow?: boolean;
}

// Page shell for every screen before sign-in (Figma 1:2059 and siblings):
// header, photo panel with a rounded top-right corner on the left, white card
// centred in the space on the right, and the footer at the bottom.
export function UnauthLayout({
  children,
  showLegalLine = false,
  footer = "links",
  glow = true,
}: UnauthLayoutProps) {
  return (
    <div className="bg-signin-bg text-navy-100 relative flex min-h-screen flex-col overflow-hidden">
      {glow && (
        <img
          src="/images/signin-glow.svg"
          alt=""
          aria-hidden="true"
          width={1368}
          height={1368}
          className="pointer-events-none absolute left-[calc(16.67%-285px)] top-[340px] hidden max-w-none lg:block"
        />
      )}
      <UnauthHeader />

      <div className="relative flex flex-1">
        {/* Photo panel: decorative, no text over it; hidden on small screens. */}
        <aside className="rounded-tr-hero relative hidden w-[42%] max-w-[583px] shrink-0 overflow-hidden lg:block">
          <img
            src="/images/signin-photo.jpg"
            alt=""
            className="absolute inset-0 h-full w-full object-cover object-[41%_center]"
          />
        </aside>

        <div className="flex min-w-0 flex-1 flex-col px-4 lg:px-10">
          {/* The card takes the free space and sits centred in it... */}
          <main className="flex flex-1 items-center justify-center py-10 lg:py-16">
            <div className="rounded-panel w-full max-w-[526px] bg-white px-6 py-10 sm:px-16 sm:py-12">
              {/* Mobile: no photo, so the product name sits at the top of the card. */}
              <p className="text-text-secondary mb-4 text-xs font-medium tracking-[1.04px] lg:hidden">
                {BRAND.eyebrow}
              </p>
              {children}
              {showLegalLine && (
                <div className="mt-8">
                  <LegalLine />
                </div>
              )}
            </div>
          </main>
          {/* ...and the footer stays at the bottom of the page. */}
          <UnauthFooter variant={footer} />
        </div>
      </div>
    </div>
  );
}
