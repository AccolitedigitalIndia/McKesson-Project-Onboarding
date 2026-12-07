import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { INVITATION_SENT } from "../../content/signinCopy";

const goToStep = vi.fn();
const postRequestInvitation = vi.fn();

// The screen under test needs neither a router nor the layout chrome.
vi.mock("../../hooks/signin/useSignin", () => ({
  SIGNIN_STATE_KEY: ["signin", "state"],
  useGoToStep: () => ({ goToStep, recover: vi.fn() }),
}));
vi.mock("../../components/signin/SignInLayout", () => ({
  SignInLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));
vi.mock("../../services/signinApi", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/signinApi")>()),
  postRequestInvitation: (email: string) => postRequestInvitation(email),
}));

import { ExpiredRoute } from "../activate";

const ExpiredScreen = ExpiredRoute.options.component as () => React.JSX.Element;

function submit(email = "amit.patel@patelophthalmology.example") {
  render(<ExpiredScreen />);
  fireEvent.change(screen.getByLabelText(/email/i), { target: { value: email } });
  fireEvent.submit(screen.getByLabelText(/email/i).closest("form") as HTMLFormElement);
}

describe("Expired invitation (2.5): request a new invitation", () => {
  beforeEach(() => {
    goToStep.mockReset();
    postRequestInvitation.mockReset();
  });

  it("shows the sent message when an invitation was sent", async () => {
    postRequestInvitation.mockResolvedValue({ step: "invitation_sent" });

    submit();

    expect(await screen.findByText(INVITATION_SENT)).toBeTruthy();
    expect(goToStep).not.toHaveBeenCalled();
  });

  it("does not say 'sent' when the answer is the failed screen", async () => {
    const failed = { step: "failed", reference: "MCK-AUTH-1234" };
    postRequestInvitation.mockResolvedValue(failed);

    submit();

    await waitFor(() => expect(goToStep).toHaveBeenCalledWith(failed));
    expect(screen.queryByText(INVITATION_SENT)).toBeNull();
  });
});
