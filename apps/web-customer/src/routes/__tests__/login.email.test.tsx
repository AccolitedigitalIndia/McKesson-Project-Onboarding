import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { EMAIL_SCREEN } from "../../content/signinCopy";
import { ApiError } from "../../services/onboardingApi";

// The email step of sign-in (0.1): the route and the form are real; the router, the layout and the
// identify call are replaced.
const goToStep = vi.fn();
const mutateAsync = vi.fn();
const navigate = vi.fn();

vi.mock("@tanstack/react-router", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-router")>()),
  useNavigate: () => navigate,
}));
vi.mock("../../hooks/signin/useSignin", () => ({
  useGoToStep: () => ({ goToStep }),
  useIdentify: () => ({ mutateAsync }),
}));
vi.mock("../../components/signin/SignInLayout", () => ({
  SignInLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  LegalLine: () => null,
}));
// TextLink wraps the router's Link, which needs a RouterProvider.
vi.mock("@mckesson/ui", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@mckesson/ui")>()),
  TextLink: ({ children }: { children: React.ReactNode }) => <a href="/">{children}</a>,
}));
vi.mock("../../components/signin/SignInHelp", () => ({ SignInHelp: () => null }));

import { Route } from "../login";

const EmailScreen = Route.options.component as () => React.JSX.Element;

function submit(email: string) {
  render(<EmailScreen />);
  const input = document.getElementById("email") as HTMLInputElement;
  fireEvent.change(input, { target: { value: email } });
  fireEvent.submit(input.closest("form") as HTMLFormElement);
}

describe("Sign-in email step (0.1)", () => {
  beforeEach(() => {
    goToStep.mockReset();
    mutateAsync.mockReset();
    navigate.mockReset();
  });

  // A reserved domain passes the page's own check; the backend refuses it with 422.
  it("shows the invalid-email message next to the field when the backend refuses it (422)", async () => {
    mutateAsync.mockRejectedValue(new ApiError(422));

    submit("qa-not-a-user@example.invalid");

    await waitFor(() => expect(screen.getByText(EMAIL_SCREEN.invalidEmail)).toBeTruthy());
    expect(navigate).not.toHaveBeenCalled();
    expect(goToStep).not.toHaveBeenCalled();
  });

  it("clears the refused message as soon as the address is edited", async () => {
    mutateAsync.mockRejectedValue(new ApiError(422));
    submit("qa-not-a-user@example.invalid");
    await waitFor(() => expect(screen.getByText(EMAIL_SCREEN.invalidEmail)).toBeTruthy());

    fireEvent.change(document.getElementById("email") as HTMLInputElement, {
      target: { value: "qa-not-a-user@example.invali" },
    });

    expect(screen.queryByText(EMAIL_SCREEN.invalidEmail)).toBeNull();
  });

  it("still sends any other failure to the error page", async () => {
    mutateAsync.mockRejectedValue(new ApiError(500));

    submit("a@clinic.example");

    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(screen.queryByText(EMAIL_SCREEN.invalidEmail)).toBeNull();
  });
});
