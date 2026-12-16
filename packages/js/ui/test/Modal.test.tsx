// Author: Mehzabeen Malik

import { fireEvent, render, screen } from "@testing-library/react";
import { useRef } from "react";
import { describe, expect, it, vi } from "vitest";
import { Modal } from "../src";

function FocusModal() {
  const ref = useRef<HTMLButtonElement>(null);
  return (
    <Modal open onClose={vi.fn()} title="Title" initialFocusRef={ref}>
      <button type="button">First</button>
      <button type="button" ref={ref}>
        Second
      </button>
    </Modal>
  );
}

describe("Modal", () => {
  it("is a dialog named by its title and described by its description", () => {
    render(
      <Modal open onClose={vi.fn()} title="Your session is about to expire" description="Why">
        Body
      </Modal>,
    );
    const dialog = screen.getByRole("dialog", { name: "Your session is about to expire" });
    expect(dialog.getAttribute("aria-describedby")).toBe(screen.getByText("Why").id);
    expect(dialog.className).toContain("backdrop:bg-(--modal-scrim)");
    expect(dialog.className).toContain("rounded-(--modal-radius)");
    expect(dialog.className).toContain("text-center");
  });

  it("renders nothing inside while closed", () => {
    const { container } = render(
      <Modal open={false} onClose={vi.fn()} title="Hidden">
        Body
      </Modal>,
    );
    const dialog = container.querySelector("dialog")!;
    expect(dialog.hasAttribute("open")).toBe(false);
    expect(dialog.textContent).toBe("");
  });

  it("Escape asks the parent to close instead of closing itself", () => {
    const onClose = vi.fn();
    const { container } = render(
      <Modal open onClose={onClose} title="Title">
        Body
      </Modal>,
    );
    const cancel = new Event("cancel", { cancelable: true });
    fireEvent(container.querySelector("dialog")!, cancel);
    expect(onClose).toHaveBeenCalledOnce();
    expect(cancel.defaultPrevented).toBe(true);
  });

  it("closes on an overlay click only when closeOnBackdropClick is set", () => {
    const onClose = vi.fn();
    const { container, rerender } = render(
      <Modal open onClose={onClose} title="Title">
        Body
      </Modal>,
    );
    const dialog = container.querySelector("dialog")!;
    fireEvent.click(dialog, { clientX: 500, clientY: 500 });
    expect(onClose).not.toHaveBeenCalled();

    rerender(
      <Modal open onClose={onClose} title="Title" closeOnBackdropClick>
        Body
      </Modal>,
    );
    fireEvent.click(screen.getByText("Body"));
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(dialog, { clientX: 500, clientY: 500 });
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("focuses initialFocusRef when it opens", () => {
    render(<FocusModal />);
    expect(document.activeElement?.textContent).toBe("Second");
  });

  it("left-aligns with align=start", () => {
    render(
      <Modal open onClose={vi.fn()} title="Form" align="start">
        Body
      </Modal>,
    );
    expect(screen.getByRole("dialog").className).toContain("text-left");
  });
});
