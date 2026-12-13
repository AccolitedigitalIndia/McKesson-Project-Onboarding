import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CODE_SCREEN, RATE_LIMITED, RESET_CODE_SCREEN } from "../../content/signinCopy";
import { ApiError } from "../../services/onboardingApi";

// The emailed-code step of the okta_js password reset (3.7): the route renders CodeStep wired to
// the recovery transport. The router, the layout and the code boxes are replaced; CodeStep, the
// step-action hook and the route's own wiring are real.
const goToStep = vi.fn();
const recover = vi.fn();
const postRecoveryCode = vi.fn();
const postRecoveryResend = vi.fn();

vi.mock("@mckesson/api-types", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@mckesson/api-types")>()),
  WEB_ENV: { signinTransport: "okta_js" },
}));
vi.mock("../../hooks/signin/useSignin", () => ({
  SIGNIN_STATE_KEY: ["signin", "state"],
  useGoToStep: () => ({ goToStep, recover }),
}));
vi.mock("../../hooks/signin/useRequireStep", () => ({
  useRequireStep: () => ({ ready: true, maskedEmail: "a••••••@patelophthalmology.com" }),
}));
vi.mock("../../components/signin/SignInLayout", () => ({
  SignInLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));
vi.mock("../../components/signin/CodeForm", () => ({
  CodeForm: (p: {
    intro: string;
    error: { title?: string; text: string } | null;
    status: string | null;
    code: string;
    onCodeChange: (c: string) => void;
    onSubmit: () => void;
    onResend: () => void;
  }) => (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        p.onSubmit();
      }}
    >
      <p>{p.intro}</p>
      {p.error && <p role="alert">{p.error.text}</p>}
      {p.status && <p>{p.status}</p>}
      <input aria-label="code" value={p.code} onChange={(e) => p.onCodeChange(e.target.value)} />
      <button type="submit">go</button>
      <button type="button" onClick={p.onResend}>
        resend
      </button>
    </form>
  ),
}));
vi.mock("../../services/signinTransport", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/signinTransport")>()),
  postRecoveryCode: (code: string) => postRecoveryCode(code),
  postRecoveryResend: () => postRecoveryResend(),
}));

import { ResetSentRoute } from "../recovery";

const ResetSent = ResetSentRoute.options.component as () => React.JSX.Element;

function enter(code: string) {
  render(<ResetSent />);
  fireEvent.change(screen.getByLabelText("code"), { target: { value: code } });
  fireEvent.submit(screen.getByLabelText("code").closest("form") as HTMLFormElement);
}

describe("Reset code step (3.7) under okta_js", () => {
  beforeEach(() => {
    goToStep.mockReset();
    recover.mockReset();
    postRecoveryCode.mockReset();
    postRecoveryResend.mockReset();
  });

  it("asks for the emailed code, naming the masked address", () => {
    render(<ResetSent />);

    expect(
      screen.getByText(RESET_CODE_SCREEN.sentTo("a••••••@patelophthalmology.com")),
    ).toBeTruthy();
  });

  it("does not call Okta for a code that is not six digits", () => {
    enter("123");

    expect(postRecoveryCode).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toBe(CODE_SCREEN.incomplete);
  });

  it("sends the code and follows the step Okta answers with", async () => {
    postRecoveryCode.mockResolvedValue({ step: "set_new_password" });

    enter("123456");

    await waitFor(() => expect(goToStep).toHaveBeenCalledWith({ step: "set_new_password" }));
    expect(postRecoveryCode).toHaveBeenCalledWith("123456");
  });

  it("shows the attempt count for a wrong code and stays on the step", async () => {
    postRecoveryCode.mockResolvedValue({
      step: "reset_sent",
      error: "invalid_code",
      attempt: 1,
      maxAttempts: 3,
    });

    enter("111111");

    expect((await screen.findByRole("alert")).textContent).toBe(CODE_SCREEN.wrongCode(1, 3));
    expect(goToStep).not.toHaveBeenCalled();
  });

  it("shows the rate-limit message on a 429", async () => {
    postRecoveryCode.mockRejectedValue(new ApiError(429, "slow down"));

    enter("123456");

    expect((await screen.findByRole("alert")).textContent).toBe(RATE_LIMITED);
    expect(recover).not.toHaveBeenCalled();
  });

  it("asks the BFF what state the attempt is in when the call fails", async () => {
    postRecoveryCode.mockRejectedValue(new Error("offline"));

    enter("123456");

    await waitFor(() => expect(recover).toHaveBeenCalledTimes(1));
    expect(goToStep).not.toHaveBeenCalled();
  });

  it("resends the code through the recovery transport", async () => {
    postRecoveryResend.mockResolvedValue({ step: "reset_sent" });
    render(<ResetSent />);

    fireEvent.click(screen.getByText("resend"));

    await waitFor(() => expect(postRecoveryResend).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(CODE_SCREEN.resent)).toBeTruthy();
  });
});
