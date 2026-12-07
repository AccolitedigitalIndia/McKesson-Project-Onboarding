import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CREATE_PASSKEY_SCREEN, RATE_LIMITED } from "../../content/signinCopy";
import { ApiError } from "../../services/onboardingApi";

const goToStep = vi.fn();
const recover = vi.fn();
const postActivationPasskeyOptions = vi.fn();
const createPasskey = vi.fn();

// The screen under test needs neither a router nor the layout chrome.
vi.mock("../../hooks/signin/useSignin", () => ({
  SIGNIN_STATE_KEY: ["signin", "state"],
  useGoToStep: () => ({ goToStep, recover }),
}));
vi.mock("../../hooks/signin/useRequireStep", () => ({
  useRequireStep: () => ({ ready: true }),
}));
vi.mock("../../components/signin/SignInLayout", () => ({
  SignInLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));
vi.mock("../../lib/webauthn", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../lib/webauthn")>()),
  passkeysSupported: () => true,
  createPasskey: (...args: unknown[]) => createPasskey(...args),
}));
vi.mock("../../services/signinApi", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/signinApi")>()),
  postActivationPasskeyOptions: () => postActivationPasskeyOptions(),
}));

import { PasskeyRoute } from "../activate";

const PasskeyScreen = PasskeyRoute.options.component as () => React.JSX.Element;

function renderScreen() {
  // No cached options (a refresh): the screen asks for fresh ones first.
  const client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      <PasskeyScreen />
    </QueryClientProvider>,
  );
}

describe("Set up a passkey (2.7): when fresh options don't arrive", () => {
  beforeEach(() => {
    goToStep.mockReset();
    recover.mockReset();
    postActivationPasskeyOptions.mockReset();
    createPasskey.mockReset();
  });

  it("offers Try again and the skip, and Try again asks for options again", async () => {
    postActivationPasskeyOptions.mockRejectedValueOnce(new ApiError(429));

    renderScreen();

    expect(await screen.findByText(RATE_LIMITED)).toBeTruthy();
    expect(screen.getByRole("button", { name: CREATE_PASSKEY_SCREEN.skip })).toBeTruthy();
    expect(createPasskey).not.toHaveBeenCalled();

    // Once the limit has passed, Try again works without reloading the page.
    postActivationPasskeyOptions.mockResolvedValueOnce({
      step: "create_passkey",
      passkeyOptions: { challenge: "abc" },
    });
    createPasskey.mockReturnValue(new Promise(() => {})); // the browser prompt stays open
    fireEvent.click(screen.getByRole("button", { name: CREATE_PASSKEY_SCREEN.tryAgain }));

    expect(await screen.findByText(CREATE_PASSKEY_SCREEN.waiting)).toBeTruthy();
    expect(postActivationPasskeyOptions).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(RATE_LIMITED)).toBeNull();
  });

  it("offers Try again and the skip when the request failed and recovery kept this step", async () => {
    postActivationPasskeyOptions.mockRejectedValueOnce(new ApiError(500));

    renderScreen();

    expect(
      await screen.findByRole("button", { name: CREATE_PASSKEY_SCREEN.tryAgain }),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: CREATE_PASSKEY_SCREEN.skip })).toBeTruthy();
    expect(recover).toHaveBeenCalledTimes(1);
  });

  it("ignores a second Try again while the first is still asking for options", async () => {
    postActivationPasskeyOptions.mockRejectedValueOnce(new ApiError(429));
    renderScreen();
    const tryAgain = await screen.findByRole("button", { name: CREATE_PASSKEY_SCREEN.tryAgain });

    let answer: (value: unknown) => void = () => {};
    postActivationPasskeyOptions.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
    createPasskey.mockReturnValue(new Promise(() => {})); // the browser prompt stays open
    fireEvent.click(tryAgain);
    fireEvent.click(tryAgain);
    answer({ step: "create_passkey", passkeyOptions: { challenge: "abc" } });

    // The first retry was not aborted by the second click: its prompt opens.
    expect(await screen.findByText(CREATE_PASSKEY_SCREEN.waiting)).toBeTruthy();
    expect(createPasskey).toHaveBeenCalledTimes(1);
    expect(postActivationPasskeyOptions).toHaveBeenCalledTimes(2);
  });
});
