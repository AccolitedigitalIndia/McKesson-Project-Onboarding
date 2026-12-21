// Author: Mehzabeen Malik
//
// Messages and separators: the design system's Alerts, and the status line
// and divider from the sign-in designs (Figma "CR - UI Sign In - Create Account").

import type { ComponentType, ReactNode } from "react";
import {
  CheckCircleIcon,
  ErrorIcon,
  InfoIcon,
  PauseIcon,
  WarningIcon,
  type IconProps,
} from "./icons";

export type AlertType = "info" | "warning" | "error" | "success" | "paused";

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
    Icon: CheckCircleIcon,
    role: "status",
  },
  // On hold (Figma "UI - case details", 7695:190): Navy · 5 with the pause circle.
  paused: {
    panel: "bg-(--alert-paused-bg)",
    icon: "text-(--alert-paused-icon)",
    Icon: PauseIcon,
    role: "status",
  },
};

/**
 * Alert banner (design system "Alerts", 7520:1969): a 12px-radius panel with 20/16 padding, a
 * Material Symbols icon (info, warning, error, check_circle), an optional Semibold title, then
 * Regular text, all Navy · 100. Error and warning alerts are announced at once (role="alert");
 * info and success politely (role="status"). Without a title the text sits next to the icon.
 *
 * Two sizes, as in Figma's "Button" property:
 *   no `actions`  M 14/24, a 16px icon, 12px between title and text
 *   `actions`     L 16/24, a 20px icon, 8px between title and text, then a row of actions
 *                 (a Tertiary button and a Primary link, 12px apart) 20px below
 */
export function Alert({
  id,
  type = "error",
  title,
  actions,
  live = true,
  size,
  actionsAlign = "start",
  children,
}: {
  /** "l": 16/24 with a 20px icon. Defaults to "l" with `actions`, else "m". */
  size?: "m" | "l";
  /** Where the actions sit: "end" puts them at the right (Figma "UI - case details"). */
  actionsAlign?: "start" | "end";
  id?: string;
  /** False for an alert that is part of the page's content (a list of action items), not a
   * message about something that just happened: it is then not announced. */
  live?: boolean;
  /** Figma "Type". Defaults to error. */
  type?: AlertType;
  title?: string;
  /** Figma "Button=True": the alert's actions, e.g. a Tertiary Button and a TextButton. */
  actions?: ReactNode;
  children: ReactNode;
}) {
  const { panel, icon: iconColor, Icon, role } = ALERT_TYPES[type];
  const large = size ? size === "l" : actions !== undefined;
  // The icon is the height of one line of the title: 16px at 14/24, 20px at 16/24.
  const icon = <Icon size={large ? 20 : 16} className={`${iconColor} shrink-0`} />;
  return (
    <div
      id={id}
      role={live ? role : undefined}
      data-type={type}
      className={`${large ? "type-body-l gap-5" : "type-body-m gap-3"} rounded-(--alert-radius) text-(--alert-fg) flex flex-col px-5 py-4 ${panel}`}
    >
      <div className={`flex flex-col ${large ? "gap-2" : "gap-3"}`}>
        {title ? (
          <>
            <p className="flex items-center gap-1 font-semibold">
              {icon}
              {title}
            </p>
            <div>{children}</div>
          </>
        ) : (
          <div className="flex items-start gap-1">
            <span className="flex h-6 items-center">{icon}</span>
            <div>{children}</div>
          </div>
        )}
      </div>
      {actions && (
        <div
          className={`flex flex-wrap items-center gap-3 ${actionsAlign === "end" ? "justify-end" : ""}`}
        >
          {actions}
        </div>
      )}
    </div>
  );
}

/** The error under a control that has no error text of its own (a radio group, a list of
 * people): S 12/16 in the field error red, announced at once. Nothing when there is no error. */
export function FieldError({ children }: { children?: ReactNode }) {
  if (!children) return null;
  return (
    <p role="alert" className="type-body-s text-(--field-error-fg) m-0">
      {children}
    </p>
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
