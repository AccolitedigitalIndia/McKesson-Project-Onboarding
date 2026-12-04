import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PASSKEY_SCREEN, REPLACE_PASSKEY_SCREEN } from "../../../content/signinCopy";
import { PasskeyError } from "../../../lib/webauthn";

// 3.11 "Can't use your passkey?" on the choice screen, and 3.12 the new-passkey offer
// after the password and the code.

const goToStep = vi.fn();
const recover = vi.fn();
const requireStep = vi.fn();
const supported = vi.fn(() => true);
const createPasskey = vi.fn();
const postPasskeyLost = vi.fn();
const postPasskeyReplaceOptions = vi.fn();
const postPasskeyReplace = vi.fn();
const postPasskeyReplaceSkip = vi.fn();

vi.mock("@tanstack/react-router", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-router")>()),
  useNavigate: () => vi.fn(),
}));
vi.mock("../../../hooks/signin/useSignin", () => ({
  SIGNIN_STATE_KEY: ["signin", "state"],
  useGoToStep: () => ({ goToStep, recover }),
  useCancelSignin: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));
vi.mock("../../../hooks/signin/useRequireStep", () => ({
  useRequireStep: (step: string) => requireStep(step),
}));
vi.mock("../../../components/signin/SignInLayout", () => ({
  SignInLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));
vi.mock("../../../lib/webauthn", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../../lib/webauthn")>()),
  passkeysSupported: () => supported(),
  createPasskey: (...args: unknown[]) => createPasskey(...args),
}));
vi.mock("../../../services/signinTransport", () => ({
  postPasskeyOptions: vi.fn(),
  postPasskeySignin: vi.fn(),
  postSwitchMethod: vi.fn(),
  postPasskeyLost: () => postPasskeyLost(),
  postPasskeyReplaceOptions: () => postPasskeyReplaceOptions(),
  postPasskeyReplace: (credential: unknown) => postPasskeyReplace(credential),
  postPasskeyReplaceSkip: () => postPasskeyReplaceSkip(),
}));

import { Route as MethodRoute } from "../method";
import { Route as NewPasskeyRoute } from "../new-passkey";

const MethodScreen = MethodRoute.options.component as () => React.JSX.Element;
const NewPasskeyScreen = NewPasskeyRoute.options.component as () => React.JSX.Element;

function renderScreen(Screen: () => React.JSX.Element) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Screen />
    </QueryClientProvider>,
  );
}

const DONE = { step: "done", redirectTo: "/home" };
const OPTIONS = { step: "replace_passkey", passkeyOptions: { challenge: "abc" } };

beforeEach(() => {
  for (const fn of [
    goToStep,
    recover,
    createPasskey,
    postPasskeyLost,
    postPasskeyReplaceOptions,
    postPasskeyReplace,
    postPasskeyReplaceSkip,
  ]) {
    fn.mockReset();
  }
  supported.mockReturnValue(true);
  requireStep.mockReturnValue({ ready: true, maskedEmail: "p••••••@example.com", error: null });
});

describe("Choose how to log in (3.3): can't use your passkey (3.11)", () => {
  it("goes to the password through the lost-passkey path", async () => {
    const password = { step: "password", lostPasskey: true };
    postPasskeyLost.mockResolvedValue(password);
    renderScreen(MethodScreen);

    fireEvent.click(screen.getByRole("button", { name: PASSKEY_SCREEN.cantUsePasskey }));

    await vi.waitFor(() => expect(goToStep).toHaveBeenCalledWith(password));
    expect(postPasskeyLost).toHaveBeenCalledTimes(1);
  });
});

describe("Set up a new passkey (3.12)", () => {
  it("sets up the new passkey, then signs in", async () => {
    postPasskeyReplaceOptions.mockResolvedValue(OPTIONS);
    createPasskey.mockResolvedValue({ id: "cred-new" });
    postPasskeyReplace.mockResolvedValue(DONE);
    renderScreen(NewPasskeyScreen);

    // Nothing starts until the customer chooses.
    expect(postPasskeyReplaceOptions).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: REPLACE_PASSKEY_SCREEN.setUp }));

    await vi.waitFor(() => expect(goToStep).toHaveBeenCalledWith(DONE));
    expect(createPasskey.mock.calls[0]?.[0]).toEqual({ challenge: "abc" });
    expect(postPasskeyReplace).toHaveBeenCalledWith({ id: "cred-new" });
    expect(postPasskeyReplaceSkip).not.toHaveBeenCalled();
  });

  it("Not now signs in without a new passkey", async () => {
    postPasskeyReplaceSkip.mockResolvedValue(DONE);
    renderScreen(NewPasskeyScreen);

    expect(screen.getByText(REPLACE_PASSKEY_SCREEN.notNowHint)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: REPLACE_PASSKEY_SCREEN.notNow }));

    await vi.waitFor(() => expect(goToStep).toHaveBeenCalledWith(DONE));
    expect(postPasskeyReplaceOptions).not.toHaveBeenCalled();
  });

  it("offers Try again and Not now after a cancelled prompt", async () => {
    postPasskeyReplaceOptions.mockResolvedValue(OPTIONS);
    createPasskey.mockRejectedValue(new PasskeyError("cancelled"));
    renderScreen(NewPasskeyScreen);

    fireEvent.click(screen.getByRole("button", { name: REPLACE_PASSKEY_SCREEN.setUp }));

    expect(await screen.findByText(REPLACE_PASSKEY_SCREEN.cancelled)).toBeTruthy();
    expect(screen.getByRole("button", { name: REPLACE_PASSKEY_SCREEN.tryAgain })).toBeTruthy();
    expect(screen.getByRole("button", { name: REPLACE_PASSKEY_SCREEN.notNow })).toBeTruthy();
    expect(postPasskeyReplace).not.toHaveBeenCalled();
  });

  it("shows the failure when the server refuses the new passkey", async () => {
    postPasskeyReplaceOptions.mockResolvedValue(OPTIONS);
    createPasskey.mockResolvedValue({ id: "cred-new" });
    postPasskeyReplace.mockResolvedValue({ step: "replace_passkey", error: "passkey_failed" });
    renderScreen(NewPasskeyScreen);

    fireEvent.click(screen.getByRole("button", { name: REPLACE_PASSKEY_SCREEN.setUp }));

    expect(await screen.findByText(REPLACE_PASSKEY_SCREEN.failed)).toBeTruthy();
    expect(goToStep).not.toHaveBeenCalled();
  });

  it("shows the failure again after a refresh", () => {
    requireStep.mockReturnValue({ ready: true, maskedEmail: "", error: "passkey_failed" });
    renderScreen(NewPasskeyScreen);

    expect(screen.getByText(REPLACE_PASSKEY_SCREEN.failed)).toBeTruthy();
    expect(screen.getByRole("button", { name: REPLACE_PASSKEY_SCREEN.tryAgain })).toBeTruthy();
  });

  it("only offers Continue on a device that can't create passkeys", async () => {
    supported.mockReturnValue(false);
    postPasskeyReplaceSkip.mockResolvedValue(DONE);
    renderScreen(NewPasskeyScreen);

    expect(screen.getByText(REPLACE_PASSKEY_SCREEN.unsupported)).toBeTruthy();
    expect(screen.queryByRole("button", { name: REPLACE_PASSKEY_SCREEN.setUp })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: REPLACE_PASSKEY_SCREEN.continue }));

    await vi.waitFor(() => expect(goToStep).toHaveBeenCalledWith(DONE));
  });

  it("ignores a second click while the first is still asking for options", async () => {
    let answer: (value: unknown) => void = () => {};
    postPasskeyReplaceOptions.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
    createPasskey.mockReturnValue(new Promise(() => {})); // the browser prompt stays open
    renderScreen(NewPasskeyScreen);
    const setUp = screen.getByRole("button", { name: REPLACE_PASSKEY_SCREEN.setUp });

    fireEvent.click(setUp);
    fireEvent.click(setUp);
    answer(OPTIONS);

    expect(await screen.findByRole("status")).toBeTruthy();
    expect(postPasskeyReplaceOptions).toHaveBeenCalledTimes(1);
    expect(createPasskey).toHaveBeenCalledTimes(1);
  });
});
