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
 * Alert banner (design system "Alerts", 7418:2804): a 12px-radius panel,
 * a 16px Material Symbols icon (info, warning, error, verified), an optional
 * 12/16 semibold title, then 12/16 text. Error and warning alerts are
 * announced at once (role="alert"); info and success politely (role="status").
 * Without a title the text sits next to the icon.
 */
export function Alert({
  id,
  type = "error",
  title,
  children,
}: {
  id?: string;
  /** Figma "Type". Defaults to error. */
  type?: AlertType;
  title?: string;
  children: ReactNode;
}) {
  const { panel, icon: iconColor, Icon, role } = ALERT_TYPES[type];
  // 16px, the height of one 12/16 line.
  const icon = <Icon size={16} className={`${iconColor} shrink-0`} />;
  return (
    <div
      id={id}
      role={role}
      data-type={type}
      className={`type-body-s rounded-(--alert-radius) text-(--alert-fg) flex flex-col gap-3 px-5 py-4 ${panel}`}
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
