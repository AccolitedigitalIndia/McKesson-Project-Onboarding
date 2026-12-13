import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PASSWORD_LOGIN } from "../../content/passwordLoginCopy";

// The dev/QA-only password page (/login/ba): the route and the form are real; the layout and the
// three calls are replaced.
const statusCall = vi.fn();
const loginCall = vi.fn();
const setupCall = vi.fn();
const reset = vi.fn();
const assign = vi.fn();

vi.mock("../../hooks/signin/usePasswordLogin", () => ({
  usePasswordStatus: () => ({ mutateAsync: statusCall, reset, isPending: false }),
  usePasswordLogin: () => ({ mutateAsync: loginCall, reset, isPending: false }),
  useChoosePassword: () => ({ mutateAsync: setupCall, reset, isPending: false }),
}));
vi.mock("../../components/signin/SignInLayout", () => ({
  SignInLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

import { Route } from "../login/ba";

const Screen = Route.options.component as () => React.JSX.Element;
const field = (id: string) => document.getElementById(id) as HTMLInputElement;
const type = (id: string, value: string) => fireEvent.change(field(id), { target: { value } });
const submitForm = () => fireEvent.submit(document.querySelector("form")!);

async function enterEmail(email: string, answer: unknown) {
  statusCall.mockResolvedValue(answer);
  render(<Screen />);
  type("email", email);
  submitForm();
}

const HAS_PASSWORD = { exists: true, passwordSet: true, questions: ["", ""] };
const NO_PASSWORD = { exists: true, passwordSet: false, questions: ["First pet?", "First city?"] };
const UNKNOWN = { exists: false, passwordSet: false, questions: ["", ""] };

describe("Dev/QA password sign-in page (/login/ba)", () => {
  beforeEach(() => {
    for (const m of [statusCall, loginCall, setupCall, reset, assign]) m.mockReset();
    vi.stubGlobal("location", { ...window.location, assign });
  });

  it("is the path people type, and nothing links to it", () => {
    expect((Route.options as { path?: string }).path).toBe("/login/ba");
  });

  it("asks for the email first and does nothing when it is empty", () => {
    render(<Screen />);
    expect(field("email")).toBeTruthy();
    expect(document.getElementById("password")).toBeNull();
    submitForm();
    expect(statusCall).not.toHaveBeenCalled();
  });

  describe("looking the address up as it is typed", () => {
    const button = () => screen.queryByText(PASSWORD_LOGIN.continue);

    it("shows the button for a well-formed address, and looks it up once when the typing stops", async () => {
      statusCall.mockResolvedValue(HAS_PASSWORD);
      render(<Screen />);
      expect(button()).toBeNull();
      type("email", "a@example");
      expect(button()).toBeNull(); // not shaped like an email yet
      type("email", "a@example.com");
      expect(button()).not.toBeNull();
      expect(statusCall).not.toHaveBeenCalled(); // the lookup waits for the typing to stop

      await waitFor(() => expect(statusCall).toHaveBeenCalledTimes(1), { timeout: 3000 });
      expect(statusCall).toHaveBeenCalledWith({ email: "a@example.com" });
    });

    it("shows a message for an address that is not a user, and Continue goes no further", async () => {
      statusCall.mockResolvedValue(UNKNOWN);
      render(<Screen />);
      type("email", "nobody@example.com");

      await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.noAccount)).toBeTruthy(), {
        timeout: 3000,
      });
      submitForm();
      await waitFor(() => expect(statusCall).toHaveBeenCalledTimes(2)); // asked again, not cached
      expect(document.getElementById("password")).toBeNull();
    });

    it("does not look up something that is not shaped like an email", async () => {
      render(<Screen />);
      type("email", "not-an-email");
      await new Promise((r) => setTimeout(r, 700));
      expect(statusCall).not.toHaveBeenCalled();
    });

    it("hides the button when the address stops being well-formed", async () => {
      statusCall.mockResolvedValue(HAS_PASSWORD);
      render(<Screen />);
      type("email", "a@example.com");
      await waitFor(() => expect(statusCall).toHaveBeenCalledTimes(1), { timeout: 3000 });
      type("email", "a@example");
      expect(button()).toBeNull();
    });

    it("does not go on when Enter is pressed for an unknown address", async () => {
      statusCall.mockResolvedValue(UNKNOWN);
      render(<Screen />);
      type("email", "nobody@example.com");
      submitForm();

      await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.noAccount)).toBeTruthy());
      expect(document.getElementById("password")).toBeNull();
      expect(document.getElementById("dob")).toBeNull();
    });
  });

  describe("a lookup that fails", () => {
    it("shows the generic message for the address that is still typed", async () => {
      statusCall.mockRejectedValue(new Error("429"));
      render(<Screen />);
      type("email", "a@example.com");

      await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.failed)).toBeTruthy(), {
        timeout: 3000,
      });
      expect(screen.queryByText(PASSWORD_LOGIN.unavailable)).toBeNull();
    });

    it("lets the user try again: Continue runs a fresh lookup and goes on", async () => {
      statusCall.mockRejectedValueOnce(new Error("503")).mockResolvedValue(HAS_PASSWORD);
      render(<Screen />);
      type("email", "a@example.com");
      await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.failed)).toBeTruthy(), {
        timeout: 3000,
      });
      expect(screen.getByText(PASSWORD_LOGIN.continue)).toBeTruthy();

      submitForm();

      await waitFor(() => expect(field("password")).toBeTruthy());
      expect(statusCall).toHaveBeenCalledTimes(2);
      expect(screen.queryByText(PASSWORD_LOGIN.failed)).toBeNull();
    });

    it("does not reset the state of a newer lookup when an older one ends", async () => {
      let failA: (e: Error) => void = () => {};
      statusCall.mockImplementationOnce(
        () =>
          new Promise((_, reject) => {
            failA = reject;
          }),
      );
      render(<Screen />);
      type("email", "a@example.com");
      await waitFor(() => expect(statusCall).toHaveBeenCalledTimes(1), { timeout: 3000 });
      type("email", "b@example.com"); // a newer address is typed while A is in flight
      reset.mockClear();

      failA(new Error("late"));
      await new Promise((r) => setTimeout(r, 50));

      expect(reset).not.toHaveBeenCalled();
    });

    it("ignores a failure for an address that is no longer the one typed", async () => {
      let fail: (e: Error) => void = () => {};
      statusCall.mockImplementation(
        () =>
          new Promise((_, reject) => {
            fail = reject;
          }),
      );
      render(<Screen />);
      type("email", "a@example.com");
      await waitFor(() => expect(statusCall).toHaveBeenCalledTimes(1), { timeout: 3000 });

      type("email", "b"); // changed while A is still in flight
      fail(new Error("network"));
      await new Promise((r) => setTimeout(r, 50));

      expect(screen.queryByText(PASSWORD_LOGIN.failed)).toBeNull();
    });
  });

  describe("an address that already has a password", () => {
    it("keeps the email in a hidden field so a password manager pairs it with the password", async () => {
      await enterEmail("a@example.com", HAS_PASSWORD);
      await waitFor(() => expect(field("password")).toBeTruthy());

      const hidden = document.querySelector(
        'form input[type="email"][autocomplete="username"]',
      ) as HTMLInputElement;
      expect(hidden.value).toBe("a@example.com");
      expect(hidden.readOnly).toBe(true);
      expect(hidden.className).toContain("sr-only");
      expect(hidden.hasAttribute("aria-hidden")).toBe(false);
      expect(hidden.tabIndex).toBe(-1);
    });

    it("shows the generic message with the reference on a 403 role_pending (no navigation)", async () => {
      loginCall.mockResolvedValue({
        ok: false,
        status: 403,
        reference: "MCK-AUTH-12345",
        rolePending: true,
      });
      await enterEmail("a@example.com", HAS_PASSWORD);
      await waitFor(() => expect(field("password")).toBeTruthy());
      type("password", "correct horse battery");
      submitForm();

      await waitFor(() => expect(screen.getByText(/Something went wrong/)).toBeTruthy());
      expect(screen.getByText(/MCK-AUTH-12345/)).toBeTruthy();
      expect(assign).not.toHaveBeenCalled();
    });

    it("asks for the password, then loads the app from scratch", async () => {
      loginCall.mockResolvedValue({ ok: true });
      await enterEmail("  a@example.com ", HAS_PASSWORD);

      await waitFor(() => expect(field("password")).toBeTruthy());
      expect(statusCall).toHaveBeenCalledWith({ email: "a@example.com" });
      type("password", "correct horse battery");
      submitForm();

      await waitFor(() => expect(assign).toHaveBeenCalledWith("/"));
      expect(loginCall).toHaveBeenCalledWith({
        email: "a@example.com",
        password: "correct horse battery",
      });
      expect(reset).toHaveBeenCalled(); // nothing secret stays in the mutation cache
    });

    it("says the email or password is wrong on a 401 and shows the support reference", async () => {
      loginCall.mockResolvedValue({
        ok: false,
        status: 401,
        reference: "MCK-AUTH-12345",
        rolePending: false,
      });
      await enterEmail("a@example.com", HAS_PASSWORD);
      await waitFor(() => expect(field("password")).toBeTruthy());
      type("password", "not the password");
      submitForm();

      await waitFor(() =>
        expect(screen.getByText(/The email or password is incorrect\./)).toBeTruthy(),
      );
      expect(screen.getByText(/MCK-AUTH-12345/)).toBeTruthy();
      expect(assign).not.toHaveBeenCalled();
      expect(field("password").value).toBe("");
    });

    it("shows a generic message when the call itself fails", async () => {
      loginCall.mockRejectedValue(new Error("network"));
      await enterEmail("a@example.com", HAS_PASSWORD);
      await waitFor(() => expect(field("password")).toBeTruthy());
      type("password", "whatever password");
      submitForm();

      await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.failed)).toBeTruthy());
    });

    it("lets the user go back to change the email", async () => {
      await enterEmail("a@example.com", HAS_PASSWORD);
      await waitFor(() => expect(field("password")).toBeTruthy());
      fireEvent.click(screen.getByText(PASSWORD_LOGIN.back));
      expect(field("email")).toBeTruthy();
    });
  });

  describe("an address with no password yet", () => {
    async function toSetup() {
      await enterEmail("a@example.com", NO_PASSWORD);
      await waitFor(() => expect(field("dob")).toBeTruthy());
    }
    function fillSetup(password = "a brand new password", repeat = password) {
      type("dob", "1990-04-02");
      type("answer1", "Rex");
      type("answer2", "Lisbon");
      type("new-password", password);
      type("repeat-password", repeat);
    }

    it("asks for the date of birth, both questions and the new password twice", async () => {
      await toSetup();
      expect(screen.getByText("First pet?")).toBeTruthy();
      expect(screen.getByText("First city?")).toBeTruthy();
      expect(field("new-password")).toBeTruthy();
      expect(field("repeat-password")).toBeTruthy();
    });

    it("sets the password, then signs in with it and loads the app from scratch", async () => {
      setupCall.mockResolvedValue({ ok: true });
      loginCall.mockResolvedValue({ ok: true });
      await toSetup();
      fillSetup();
      submitForm();

      await waitFor(() => expect(assign).toHaveBeenCalledWith("/"));
      expect(setupCall).toHaveBeenCalledWith({
        email: "a@example.com",
        dob: "1990-04-02",
        answer1: "Rex",
        answer2: "Lisbon",
        password: "a brand new password",
      });
      expect(loginCall).toHaveBeenCalledWith({
        email: "a@example.com",
        password: "a brand new password",
      });
    });

    it("says what is missing, without calling the server, when the date or an answer is empty", async () => {
      await toSetup();
      type("answer1", "Rex");
      type("answer2", "Lisbon");
      type("new-password", "a brand new password");
      type("repeat-password", "a brand new password");
      submitForm(); // no date: a half-typed date box gives an empty value
      await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.dobMissing)).toBeTruthy());

      type("dob", "1990-04-02");
      type("answer2", "  ");
      submitForm();
      await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.answersMissing)).toBeTruthy());
      expect(setupCall).not.toHaveBeenCalled();
    });

    it("does not call the server when the two passwords differ", async () => {
      await toSetup();
      fillSetup("a brand new password", "a different password");
      submitForm();

      await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.passwordsDiffer)).toBeTruthy());
      expect(setupCall).not.toHaveBeenCalled();
    });

    it("says the details do not match on a 401, keeps the answers and drops the passwords", async () => {
      setupCall.mockResolvedValue({
        ok: false,
        status: 401,
        reference: "MCK-AUTH-54321",
        passwordRules: false,
      });
      await toSetup();
      fillSetup();
      submitForm();

      await waitFor(() => expect(screen.getByText(/The details do not match\./)).toBeTruthy());
      expect(screen.getByText(/MCK-AUTH-54321/)).toBeTruthy();
      expect(loginCall).not.toHaveBeenCalled();
      expect(field("answer1").value).toBe("Rex");
      expect(field("new-password").value).toBe("");
      expect(field("repeat-password").value).toBe("");
    });

    it("tells the user the password rule on a 422", async () => {
      setupCall.mockResolvedValue({ ok: false, status: 422, passwordRules: true });
      await toSetup();
      fillSetup("short", "short");
      submitForm();

      await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.passwordRules)).toBeTruthy());
    });

    it("goes to the password step, with a message, when the sign-in call throws after the password was set", async () => {
      setupCall.mockResolvedValue({ ok: true });
      loginCall.mockRejectedValue(new Error("network"));
      await toSetup();
      fillSetup();
      submitForm();

      await waitFor(() => expect(field("password")).toBeTruthy());
      expect(screen.getByText(PASSWORD_LOGIN.passwordSetSignIn)).toBeTruthy();
      expect(screen.getByTestId("ba-email").textContent).toBe("a@example.com");
      expect(field("password").value).toBe("");
      expect(setupCall).toHaveBeenCalledTimes(1);
    });

    it("drops the date and the answers as soon as the password is set, before the sign-in ends", async () => {
      setupCall.mockResolvedValue({ ok: true });
      loginCall.mockReturnValue(new Promise(() => {})); // the sign-in never ends
      await toSetup();
      fillSetup();
      submitForm();

      await waitFor(() => expect(loginCall).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(field("answer1").value).toBe(""));
      expect(field("answer2").value).toBe("");
      expect(field("dob").value).toBe("");
      expect(field("new-password").value).toBe("");
      expect(field("repeat-password").value).toBe("");
    });

    it("keeps no secret on the way back to the setup after the password was set and the sign-in failed", async () => {
      setupCall.mockResolvedValue({ ok: true });
      loginCall.mockResolvedValue({ ok: false, status: 401, rolePending: false });
      await toSetup();
      fillSetup();
      submitForm();
      await waitFor(() => expect(field("password")).toBeTruthy());

      fireEvent.click(screen.getByText(PASSWORD_LOGIN.back));
      type("email", "a@example.com");
      submitForm();
      await waitFor(() => expect(field("dob")).toBeTruthy());

      expect(field("dob").value).toBe("");
      expect(field("answer1").value).toBe("");
      expect(field("answer2").value).toBe("");
    });

    it("marks the field the message is about and focuses it after a failed submit", async () => {
      await toSetup();
      fillSetup("short", "short");
      submitForm();
      await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.passwordRules)).toBeTruthy());
      expect(field("new-password").getAttribute("aria-invalid")).toBe("true");
      expect(field("new-password").getAttribute("aria-describedby")).toContain("ba-error");
      expect(field("repeat-password").getAttribute("aria-invalid")).toBeNull();
      expect(document.activeElement).toBe(field("new-password"));

      type("new-password", "a brand new password");
      type("repeat-password", "a different password");
      submitForm();
      await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.passwordsDiffer)).toBeTruthy());
      expect(field("repeat-password").getAttribute("aria-invalid")).toBe("true");
      expect(field("repeat-password").getAttribute("aria-describedby")).toContain("ba-error");
      expect(field("new-password").getAttribute("aria-invalid")).toBeNull();
      expect(document.activeElement).toBe(field("repeat-password"));
    });

    it("focuses the message when no field is to blame (401)", async () => {
      setupCall.mockResolvedValue({ ok: false, status: 401, passwordRules: false });
      await toSetup();
      fillSetup();
      submitForm();

      await waitFor(() => expect(screen.getByText(/The details do not match\./)).toBeTruthy());
      expect(document.activeElement).toBe(document.getElementById("ba-error")?.parentElement);
      expect(field("repeat-password").getAttribute("aria-invalid")).toBeNull();
    });

    it.each([422, 429, 500])(
      "says something went wrong, not 'answer both questions', on a %i that is not a password rule",
      async (status) => {
        setupCall.mockResolvedValue({ ok: false, status, passwordRules: false });
        await toSetup();
        fillSetup();
        submitForm();

        await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.failed)).toBeTruthy());
        expect(screen.queryByText(PASSWORD_LOGIN.answersMissing)).toBeNull();
      },
    );

    it("goes to the password step when the password was set but the sign-in failed", async () => {
      setupCall.mockResolvedValue({ ok: true });
      loginCall.mockResolvedValue({ ok: false, status: 401, rolePending: false });
      await toSetup();
      fillSetup();
      submitForm();

      await waitFor(() => expect(field("password")).toBeTruthy());
      expect(assign).not.toHaveBeenCalled();
    });
  });

  it("says it is not available where the server has no such route (404)", async () => {
    await enterEmail("a@example.com", null);

    await waitFor(() => expect(screen.getByText(PASSWORD_LOGIN.unavailable)).toBeTruthy());
    expect(document.getElementById("password")).toBeNull();
  });
});
