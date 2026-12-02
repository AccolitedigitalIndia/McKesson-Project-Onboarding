import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { EmailPreview } from "../../../utils/messageTemplates";
import { ChannelMessagePreview } from "../ChannelMessagePreview";

const baseSms = { to: "+15551234567", content: "SMS message" };
const baseEmail = {
  to: "dr.patel@patelretina.example",
  subject: "Welcome",
  content: "Email body",
};

function setup(overrides: Partial<Parameters<typeof ChannelMessagePreview>[0]> = {}) {
  const props = {
    smsPreview: baseSms,
    emailPreview: baseEmail,
    smsEnabled: true,
    emailEnabled: true,
    onToggleSms: vi.fn(),
    onToggleEmail: vi.fn(),
    ...overrides,
  };
  return { ...render(<ChannelMessagePreview {...props} />), props };
}

// Match accessible names that come from aria-labels.
const SAVE_EMAIL = /^Save recipient \(Send via Email\)$/;
const CANCEL_EMAIL = /^Cancel editing recipient \(Send via Email\)$/;

function emailToText() {
  return screen.getByText(/^To: dr\.patel@patelretina\.example$/);
}

describe("ChannelMessagePreview — inline edit (double-click)", () => {
  it("does not render an Edit button (replaced by double-click on the To: text)", () => {
    setup({ onSaveEmail: vi.fn() });
    expect(screen.queryAllByRole("button", { name: /^Edit/ })).toHaveLength(0);
  });

  it("does NOT expose role=button on the double-click span (presentational only)", () => {
    // Regression: previously had role="button" + tabIndex={-1}, which
    // told AT the element was operable while making it unreachable by
    // keyboard. Now the span is plain presentational text with a mouse
    // gesture — no false ARIA promises.
    setup({ onSaveEmail: vi.fn() });
    const row = emailToText();
    expect(row.getAttribute("role")).toBeNull();
    expect(row.getAttribute("tabindex")).toBeNull();
  });

  it("syncs draft from a new toAddress prop when the user is not editing", () => {
    // Regression: ChannelRow's local draft state only initialized from
    // toAddress at mount. If a parent re-rendered with a new toAddress
    // (e.g. tone selector change regenerating emailPreview.to) without
    // entering edit mode in between, draft was stale and the next edit
    // would silently overwrite the fresh value.
    const { rerender } = render(
      <ChannelMessagePreview
        smsPreview={baseSms}
        emailPreview={baseEmail}
        smsEnabled
        emailEnabled
        onToggleSms={vi.fn()}
        onToggleEmail={vi.fn()}
        onSaveEmail={vi.fn()}
      />,
    );
    expect(emailToText().textContent).toBe("To: dr.patel@patelretina.example");

    const updated: EmailPreview = { ...baseEmail, to: "new.seed@example.com" };
    rerender(
      <ChannelMessagePreview
        smsPreview={baseSms}
        emailPreview={updated}
        smsEnabled
        emailEnabled
        onToggleSms={vi.fn()}
        onToggleEmail={vi.fn()}
        onSaveEmail={vi.fn()}
      />,
    );
    // Display reflects the new prop.
    expect(screen.getByText("To: new.seed@example.com")).toBeDefined();
    // And entering edit mode picks up the new value, not the original.
    fireEvent.doubleClick(screen.getByText("To: new.seed@example.com"));
    expect((screen.getByLabelText("To:") as HTMLInputElement).value).toBe("new.seed@example.com");
  });

  it("does NOT clobber an in-progress edit when the parent re-renders with a new toAddress", () => {
    // Companion to the sync test above: while isEditing is true the
    // useEffect must skip the sync — the user's in-flight typing is
    // the source of truth, not the parent prop.
    const { rerender } = render(
      <ChannelMessagePreview
        smsPreview={baseSms}
        emailPreview={baseEmail}
        smsEnabled
        emailEnabled
        onToggleSms={vi.fn()}
        onToggleEmail={vi.fn()}
        onSaveEmail={vi.fn()}
      />,
    );
    fireEvent.doubleClick(emailToText());
    const input = screen.getByLabelText("To:") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "user.typing@bounteous.com" } });

    const updated: EmailPreview = { ...baseEmail, to: "concurrent.update@example.com" };
    rerender(
      <ChannelMessagePreview
        smsPreview={baseSms}
        emailPreview={updated}
        smsEnabled
        emailEnabled
        onToggleSms={vi.fn()}
        onToggleEmail={vi.fn()}
        onSaveEmail={vi.fn()}
      />,
    );
    // Input still has the user's in-flight typing.
    expect((screen.getByLabelText("To:") as HTMLInputElement).value).toBe(
      "user.typing@bounteous.com",
    );
  });

  it("renders discoverability hints on the To: row when onSaveEmail is provided", () => {
    setup({ onSaveEmail: vi.fn() });
    const row = emailToText();
    // Cursor hint + tooltip signal that the row is interactive. No
    // hover-underline (the user found it visually noisy).
    expect(row.className).toContain("cursor-text");
    expect(row.className).not.toContain("hover:underline");
    expect(row.getAttribute("title")).toBe("Double-click to edit");
  });

  it("renders a plain To: row when onSaveEmail is not provided (no editing affordance)", () => {
    setup();
    const row = emailToText();
    expect(row.className).not.toContain("cursor-text");
    expect(row.getAttribute("title")).toBeNull();
  });

  it("double-clicking the To: text enters edit mode with the value prefilled", () => {
    setup({ onSaveEmail: vi.fn() });
    fireEvent.doubleClick(emailToText());

    const input = screen.getByLabelText("To:") as HTMLInputElement;
    expect(input.value).toBe("dr.patel@patelretina.example");
    expect(input.type).toBe("email");
    // id attribute must be HTML-valid (no spaces) — useId() guarantees this.
    expect(input.id).not.toContain(" ");
  });

  it("single-clicking the To: text does NOT enter edit mode", () => {
    setup({ onSaveEmail: vi.fn() });
    fireEvent.click(emailToText());
    expect(screen.queryByLabelText("To:")).toBeNull();
  });

  it("Save invokes onSave with the new (trimmed) value and exits edit mode", () => {
    const onSaveEmail = vi.fn();
    setup({ onSaveEmail });
    fireEvent.doubleClick(emailToText());

    const input = screen.getByLabelText("To:") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "  owen.berry@bounteous.com  " } });
    fireEvent.click(screen.getByRole("button", { name: SAVE_EMAIL }));

    expect(onSaveEmail).toHaveBeenCalledTimes(1);
    expect(onSaveEmail).toHaveBeenCalledWith("owen.berry@bounteous.com");
    expect(screen.queryByLabelText("To:")).toBeNull();
  });

  it("Save click + preceding blur (real DOM order) fires onSave exactly once", () => {
    // In the browser, mousing onto Save fires: mousedown -> input blur
    // (relatedTarget = Save button) -> click. The blur path commits the
    // edit; the follow-up click lands on a now-detached Save button
    // (React unmounts on the setIsEditing(false) re-render) so no
    // double-fire.
    const onSaveEmail = vi.fn();
    setup({ onSaveEmail });
    fireEvent.doubleClick(emailToText());

    const input = screen.getByLabelText("To:") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "owen.berry@bounteous.com" } });
    const saveBtn = screen.getByRole("button", { name: SAVE_EMAIL });
    fireEvent.blur(input, { relatedTarget: saveBtn });
    fireEvent.click(saveBtn);

    expect(onSaveEmail).toHaveBeenCalledTimes(1);
    expect(onSaveEmail).toHaveBeenCalledWith("owen.berry@bounteous.com");
  });

  it("Tabbing from the input to the Save button commits the edit", () => {
    // Regression: previously the data-edit-action="save" guard on
    // handleBlur suppressed blur-save when focus moved to Save. That
    // broke the keyboard flow — tabbing out of the input left the
    // change uncommitted, and clicking Send afterwards sent the old
    // recipient. The Cancel-only guard preserves intentional reverts
    // while letting Tab commit naturally.
    const onSaveEmail = vi.fn();
    setup({ onSaveEmail });
    fireEvent.doubleClick(emailToText());

    const input = screen.getByLabelText("To:") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "owen.berry@bounteous.com" } });
    const saveBtn = screen.getByRole("button", { name: SAVE_EMAIL });
    // Tab from input: browser fires blur with relatedTarget = next
    // focusable in DOM order, which is the Save button.
    fireEvent.blur(input, { relatedTarget: saveBtn });

    expect(onSaveEmail).toHaveBeenCalledTimes(1);
    expect(onSaveEmail).toHaveBeenCalledWith("owen.berry@bounteous.com");
  });

  it("Cancel exits edit mode without calling onSave and restores display", () => {
    const onSaveEmail = vi.fn();
    setup({ onSaveEmail });
    fireEvent.doubleClick(emailToText());

    const input = screen.getByLabelText("To:") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "different@example.com" } });
    const cancelBtn = screen.getByRole("button", { name: CANCEL_EMAIL });
    fireEvent.blur(input, { relatedTarget: cancelBtn });
    fireEvent.click(cancelBtn);

    expect(onSaveEmail).not.toHaveBeenCalled();
    expect(screen.queryByLabelText("To:")).toBeNull();
    expect(emailToText()).toBeDefined();
  });

  it("pressing Enter in the input commits the edit", () => {
    const onSaveEmail = vi.fn();
    setup({ onSaveEmail });
    fireEvent.doubleClick(emailToText());

    const input = screen.getByLabelText("To:") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "owen.berry@bounteous.com" } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(onSaveEmail).toHaveBeenCalledWith("owen.berry@bounteous.com");
    expect(screen.queryByLabelText("To:")).toBeNull();
  });

  it("pressing Escape in the input cancels the edit", () => {
    const onSaveEmail = vi.fn();
    setup({ onSaveEmail });
    fireEvent.doubleClick(emailToText());

    const input = screen.getByLabelText("To:") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "different@example.com" } });
    fireEvent.keyDown(input, { key: "Escape" });

    expect(onSaveEmail).not.toHaveBeenCalled();
    expect(screen.queryByLabelText("To:")).toBeNull();
    expect(emailToText()).toBeDefined();
  });

  it("does NOT dispatch onSave when the typed value fails native email validation", () => {
    // Pre-flight check via input.checkValidity() short-circuits an
    // invalid email before it can dispatch. Display reverts to the
    // existing toAddress; the user can re-enter edit to retry.
    const onSaveEmail = vi.fn();
    setup({ onSaveEmail });
    fireEvent.doubleClick(emailToText());

    const input = screen.getByLabelText("To:") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "not-an-email" } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(onSaveEmail).not.toHaveBeenCalled();
    expect(screen.queryByLabelText("To:")).toBeNull();
    expect(emailToText()).toBeDefined();
  });

  it("allows an empty value through (clears the override)", () => {
    // Empty trim → onSave('') → step-3.tsx's handler maps "" to
    // undefined, which clears state.recipientEmail and falls back to
    // the seed contactEmail. This must not be blocked by the validity
    // check because checkValidity() returns true for an empty input
    // without `required`.
    const onSaveEmail = vi.fn();
    setup({ onSaveEmail });
    fireEvent.doubleClick(emailToText());

    const input = screen.getByLabelText("To:") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "" } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(onSaveEmail).toHaveBeenCalledWith("");
  });

  it("blurring the input (focus elsewhere) auto-saves the current value", () => {
    const onSaveEmail = vi.fn();
    setup({ onSaveEmail });
    fireEvent.doubleClick(emailToText());

    const input = screen.getByLabelText("To:") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "owen.berry@bounteous.com" } });
    fireEvent.blur(input, { relatedTarget: document.body });

    expect(onSaveEmail).toHaveBeenCalledWith("owen.berry@bounteous.com");
    expect(screen.queryByLabelText("To:")).toBeNull();
  });
});
