// Author: Mehzabeen Malik
//
// Messages and separators: the design system's Alerts, and the status line
// and divider from the sign-in designs (Figma "CR - UI Sign In - Create Account").

import type { ComponentType, ReactNode } from "react";
import { ErrorIcon, InfoIcon, VerifiedIcon, WarningIcon, type IconProps } from "./icons";

export type AlertType = "info" | "warning" | "error" | "success";

const ALERT_TYPES: Record<
  AlertType,
  { panel: string; icon: string; Icon: ComponentType<IconProps>; role: "alert" | "status" }
> = {
  info: {
    panel: "bg-(--alert-info-bg)",
    icon: "text-(--alert-info-icon)",
    Icon: InfoIcon,
    role: "status",
  },
  warning: {
    panel: "bg-(--alert-warning-bg)",
    icon: "text-(--alert-warning-icon)",
    Icon: WarningIcon,
    role: "alert",
  },
  error: {
    panel: "bg-(--alert-error-bg)",
    icon: "text-(--alert-error-icon)",
    Icon: ErrorIcon,
    role: "alert",
  },
  success: {
    panel: "bg-(--alert-success-bg)",
    icon: "text-(--alert-success-icon)",
    Icon: VerifiedIcon,
    role: "status",
  },
};

/**
 * Alert banner (design system "Alerts", 7520:1969): a 12px-radius panel with 20px/16px padding, a
 * Material Symbols icon (info, warning, error, verified), a semibold title and the text, both
 * Navy · 100 on 24px lines. Error and warning alerts are announced at once (role="alert"); info
 * and success politely (role="status"). Without a title the text sits next to the icon.
 *
 * Two sizes, as in the design system:
 *   - plain: a 16px icon, 14px text, 12px between the title and the text;
 *   - with `actions` (Button = True): a 20px icon, 16px text, 8px between the title and the text,
 *     and under them, 12px lower, a row of buttons and links 12px apart (a tertiary Button, a
 *     TextButton).
 */
export function Alert({
  id,
  type = "error",
  title,
  actions,
  children,
}: {
  id?: string;
  /** Figma "Type". Defaults to error. */
  type?: AlertType;
  title?: string;
  /** The buttons and links under the text. Makes the alert the larger size. */
  actions?: ReactNode;
  children?: ReactNode;
}) {
  const { panel, icon: iconColor, Icon, role } = ALERT_TYPES[type];
  const large = actions != null;
  const icon = <Icon size={large ? 20 : 16} className={`${iconColor} shrink-0`} />;
  const text = large ? "type-body-l" : "type-body-m";
  return (
    <div
      id={id}
      role={role}
      data-type={type}
      className={`${text} rounded-(--alert-radius) text-(--alert-fg) flex flex-col gap-3 px-5 py-4 ${panel}`}
    >
      <div className={`flex flex-col ${large ? "gap-2" : "gap-3"}`}>
        {title ? (
          <>
            <p className="flex items-center gap-1 font-semibold">
              {icon}
              {title}
            </p>
            {children != null && <p>{children}</p>}
          </>
        ) : (
          <p className="flex items-start gap-1">
            <span className="flex h-6 items-center">{icon}</span>
            <span>{children}</span>
          </p>
        )}
      </div>
      {large && <div className="flex flex-wrap items-center gap-3">{actions}</div>}
    </div>
  );
}

/** A neutral update, announced politely ("We've sent a new code."). */
export function StatusMessage({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="type-body-m text-content-brand">
      {children}
    </p>
  );
}

/** Thin rule between sections of a card (1:2087: 0.5px, Navy · 20). */
export function Divider() {
  return <hr className="bg-(--unauth-divider) h-[0.5px] w-full rounded-[20px] border-0" />;
}
