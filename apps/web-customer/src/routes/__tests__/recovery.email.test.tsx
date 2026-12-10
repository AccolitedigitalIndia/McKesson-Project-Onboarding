import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { EMAIL_SCREEN, FORGOT_PASSWORD_SCREEN } from "../../content/signinCopy";
import { ApiError } from "../../services/onboardingApi";

// The email step of the password reset (3.6): the route, the form and the step-action hook are
// real; the router, the layout and the transport call are replaced.
const goToStep = vi.fn();
const recover = vi.fn();
const postRecoveryStart = vi.fn();

vi.mock("@tanstack/react-router", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-router")>()),
  useNavigate: () => vi.fn(),
}));
vi.mock("../../hooks/signin/useSignin", () => ({
  SIGNIN_STATE_KEY: ["signin", "state"],
  useGoToStep: () => ({ goToStep, recover }),
}));
vi.mock("../../components/signin/SignInLayout", () => ({
  SignInLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));
vi.mock("../../services/signinTransport", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/signinTransport")>()),
  postRecoveryStart: (email: string) => postRecoveryStart(email),
}));

import { ForgotPasswordRoute, ResetExpiredRoute } from "../recovery";

const ForgotPassword = ForgotPasswordRoute.options.component as () => React.JSX.Element;

const ResetExpired = ResetExpiredRoute.options.component as () => React.JSX.Element;

function submit(email: string, Screen: () => React.JSX.Element = ForgotPassword) {
  render(<Screen />);
  const input = document.getElementById("reset-email") as HTMLInputElement;
  fireEvent.change(input, { target: { value: email } });
  fireEvent.submit(input.closest("form") as HTMLFormElement);
}

describe("Forgot password email step (3.6)", () => {
  beforeEach(() => {
    goToStep.mockReset();
    recover.mockReset();
    postRecoveryStart.mockReset();
  });

  // A reserved domain passes the page's own check; the backend refuses it with 422.
  it.each(["qa-not-a-user@example.invalid", "someone@clinic.test"])(
    "shows the invalid-email message next to the field when the backend refuses %s (422)",
    async (email) => {
      postRecoveryStart.mockRejectedValue(new ApiError(422));

      submit(email);

      await waitFor(() => expect(screen.getByText(EMAIL_SCREEN.invalidEmail)).toBeTruthy());
      expect(recover).not.toHaveBeenCalled();
      expect(goToStep).not.toHaveBeenCalled();
    },
  );

  it("shows a not-found message next to the field when the address has no active account", async () => {
    postRecoveryStart.mockResolvedValue({ step: "not_found" });

    submit("nobody@clinic.example");

    await waitFor(() => expect(screen.getByText(FORGOT_PASSWORD_SCREEN.notFound)).toBeTruthy());
    expect(goToStep).not.toHaveBeenCalled();
    expect(recover).not.toHaveBeenCalled();
  });

  it("shows the not-found message on the expired-link screen too", async () => {
    postRecoveryStart.mockResolvedValue({ step: "not_found" });

    submit("nobody@clinic.example", ResetExpired);

    await waitFor(() => expect(screen.getByText(FORGOT_PASSWORD_SCREEN.notFound)).toBeTruthy());
    expect(goToStep).not.toHaveBeenCalled();
  });

  it("clears the not-found message when the address is edited", async () => {
    postRecoveryStart.mockResolvedValue({ step: "not_found" });

    submit("nobody@clinic.example");
    await waitFor(() => expect(screen.getByText(FORGOT_PASSWORD_SCREEN.notFound)).toBeTruthy());
    const input = document.getElementById("reset-email") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "nobody@clinic.exampl" } });

    expect(screen.queryByText(FORGOT_PASSWORD_SCREEN.notFound)).toBeNull();
  });

  it("clears the not-found message on the next attempt", async () => {
    postRecoveryStart.mockResolvedValueOnce({ step: "not_found" });
    postRecoveryStart.mockResolvedValueOnce({ step: "reset_sent" });

    submit("nobody@clinic.example");
    await waitFor(() => expect(screen.getByText(FORGOT_PASSWORD_SCREEN.notFound)).toBeTruthy());
    const input = document.getElementById("reset-email") as HTMLInputElement;
    fireEvent.submit(input.closest("form") as HTMLFormElement);

    await waitFor(() => expect(goToStep).toHaveBeenCalledWith({ step: "reset_sent" }));
    expect(screen.queryByText(FORGOT_PASSWORD_SCREEN.notFound)).toBeNull();
  });

  it("still asks the server where the attempt is after any other failure", async () => {
    postRecoveryStart.mockRejectedValue(new ApiError(500));

    submit("a@clinic.example");

    await waitFor(() => expect(recover).toHaveBeenCalled());
    expect(screen.queryByText(EMAIL_SCREEN.invalidEmail)).toBeNull();
  });
});
