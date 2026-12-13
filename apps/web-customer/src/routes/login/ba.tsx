import { createRoute, redirect } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { PASSWORD_LOGIN } from "../../content/passwordLoginCopy";
import {
  usePasswordLogin,
  useChoosePassword,
  usePasswordStatus,
} from "../../hooks/signin/usePasswordLogin";
import { authProvider } from "../../lib/auth";
import type { PasswordStatus } from "../../services/passwordLoginApi";
import { Route as rootRoute } from "../__root";
import { Alert, Button, Heading, Intro, PasswordField, TextButton, TextField } from "@mckesson/ui";
import { SignInLayout } from "../../components/signin/SignInLayout";

// Dev and QA only (ADR-0009): an email + password sign-in, reached by typing /login/ba. Nothing
// links here. The server decides whether it exists: where it does not, the call answers 404.
//
// One page, three steps: the email, checked as it is typed (the button appears only for an address
// that is a user here); then either the password (the address has one) or the first-time choice of
// one (date of birth + the answers to the two security questions, then the new password twice).
// Choosing a password signs the user straight in.
export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login/ba",
  beforeLoad() {
    // Already signed in: nothing to do here.
    if (authProvider.isAuthenticated()) {
      throw redirect({ to: "/" });
    }
  },
  component: BasicAuthScreen,
});

type Step = "email" | "password" | "setup";
type Problem = { text: string; reference?: string } | null;

// Only an address shaped like an email is looked up, a moment after the typing stops.
const EMAIL_SHAPE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const LOOKUP_DELAY_MS = 400;
const MIN_PASSWORD_LENGTH = 12;

function BasicAuthScreen() {
  const status = usePasswordStatus();
  const login = usePasswordLogin();
  const setPasswordCall = useChoosePassword();
  const [step, setStep] = useState<Step>("email");
  const [email, setEmail] = useState("");
  const [found, setFound] = useState<{ email: string; status: PasswordStatus } | null>(null);
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [dob, setDob] = useState("");
  const [answer1, setAnswer1] = useState("");
  const [answer2, setAnswer2] = useState("");
  const [questions, setQuestions] = useState<[string, string]>(["", ""]);
  const [error, setError] = useState<Problem>(null);
  const typed = useRef("");
  typed.current = email.trim();

  const busy = status.isPending || login.isPending || setPasswordCall.isPending;
  const known = found !== null && found.email === typed.current ? found.status : null;

  function forget(keepDetails = false) {
    // Nothing secret stays in the page or in the mutation cache after an attempt. After a failed
    // first-time attempt the date and answers stay (to correct one), the passwords never do.
    status.reset();
    login.reset();
    setPasswordCall.reset();
    setPassword("");
    setRepeat("");
    if (!keepDetails) {
      setAnswer1("");
      setAnswer2("");
      setDob("");
    }
  }

  function startOver() {
    forget();
    setError(null);
    setFound(null);
    setStep("email");
  }

  async function lookup(value: string): Promise<PasswordStatus | null> {
    try {
      const result = await status.mutateAsync({ email: value });
      // Ignore an answer (or a failure) for something that is no longer what is typed.
      const current = value === typed.current;
      if (result === null) {
        if (current) setError({ text: PASSWORD_LOGIN.unavailable });
        return null;
      }
      if (current) setFound({ email: value, status: result });
      return result;
    } catch {
      if (value === typed.current) setError({ text: PASSWORD_LOGIN.failed });
      return null;
    } finally {
      status.reset();
    }
  }

  // Look the address up a moment after the typing stops.
  useEffect(() => {
    const value = email.trim();
    if (step !== "email" || !EMAIL_SHAPE.test(value)) return;
    const timer = setTimeout(() => void lookup(value), LOOKUP_DELAY_MS);
    return () => clearTimeout(timer);
  }, [email, step]);

  async function signIn(pw: string): Promise<boolean> {
    const result = await login.mutateAsync({ email: email.trim(), password: pw });
    if (result.ok) {
      // A full load, like the return from Okta: the app reads the new session from scratch.
      window.location.assign("/");
      return true;
    }
    if (result.status === 401) {
      setError({ text: PASSWORD_LOGIN.wrong, reference: result.reference });
    } else if (result.status === 404) {
      setError({ text: PASSWORD_LOGIN.unavailable });
    } else {
      setError({ text: PASSWORD_LOGIN.failed, reference: result.reference });
    }
    return false;
  }

  async function onEmail() {
    const value = email.trim();
    if (!value || busy) return;
    setError(null);
    const result = known ?? (await lookup(value));
    if (!result || !result.exists) return; // an unknown address goes no further
    if (result.passwordSet) {
      setStep("password");
    } else {
      setQuestions(result.questions);
      setStep("setup");
    }
  }

  async function onPassword() {
    if (!password || busy) return;
    setError(null);
    try {
      await signIn(password);
    } catch {
      setError({ text: PASSWORD_LOGIN.failed });
    } finally {
      forget();
    }
  }

  async function onSetup() {
    if (busy) return;
    // Said here, plainly, instead of a refusal from the server. (A date box gives an empty value
    // until day, month and year are all complete.)
    if (!dob) {
      setError({ text: PASSWORD_LOGIN.dobMissing });
      return;
    }
    if (!answer1.trim() || !answer2.trim()) {
      setError({ text: PASSWORD_LOGIN.answersMissing });
      return;
    }
    if (password.length < MIN_PASSWORD_LENGTH) {
      setError({ text: PASSWORD_LOGIN.passwordRules });
      return;
    }
    if (password !== repeat) {
      setError({ text: PASSWORD_LOGIN.passwordsDiffer });
      return;
    }
    setError(null);
    let passwordIsSet = false;
    try {
      const result = await setPasswordCall.mutateAsync({
        email: email.trim(),
        dob,
        answer1,
        answer2,
        password,
      });
      if (!result.ok) {
        if (result.passwordRules) {
          setError({ text: PASSWORD_LOGIN.passwordRules });
        } else if (result.status === 404) {
          setError({ text: PASSWORD_LOGIN.unavailable });
        } else if (result.status === 422) {
          setError({ text: PASSWORD_LOGIN.answersMissing });
        } else if (result.status === 401) {
          setError({ text: PASSWORD_LOGIN.setupWrong, reference: result.reference });
        } else {
          setError({ text: PASSWORD_LOGIN.failed, reference: result.reference });
        }
        return;
      }
      passwordIsSet = true;
      const signedIn = await signIn(password);
      if (!signedIn) {
        // The password is set but the sign-in did not work: go to the password step.
        setStep("password");
      }
    } catch {
      if (passwordIsSet) {
        // Set, but the sign-in call itself failed: a retry of the setup would be refused.
        setStep("password");
        setError({ text: PASSWORD_LOGIN.passwordSetSignIn });
      } else {
        setError({ text: PASSWORD_LOGIN.failed });
      }
    } finally {
      forget(true);
    }
  }

  const submit = step === "email" ? onEmail : step === "password" ? onPassword : onSetup;
  const noAccount = step === "email" && known !== null && !known.exists;
  // On the first step the button exists only for an address that is a user here.
  const showButton = step !== "email" || (known !== null && known.exists);

  return (
    <SignInLayout glow={false}>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
        className="flex flex-col gap-6"
      >
        <div className="flex flex-col gap-2">
          <Heading>{step === "setup" ? PASSWORD_LOGIN.setupTitle : PASSWORD_LOGIN.title}</Heading>
          <Intro>{step === "setup" ? PASSWORD_LOGIN.setupIntro : PASSWORD_LOGIN.intro}</Intro>
        </div>
        <div className="flex flex-col gap-4">
          {step === "email" ? (
            <TextField
              id="email"
              label={PASSWORD_LOGIN.emailLabel}
              type="email"
              autoComplete="username"
              autoFocus
              required
              value={email}
              onChange={(e) => {
                setEmail(e.target.value);
                setFound(null);
                setError(null);
              }}
            />
          ) : (
            <>
              <p className="break-all text-sm" data-testid="ba-email">
                {email.trim()}
              </p>
              <TextButton onClick={startOver}>{PASSWORD_LOGIN.back}</TextButton>
            </>
          )}
          {step !== "email" && (
            // Lets a password manager pair the password with the email; hidden from view, not from it.
            <input
              type="email"
              autoComplete="username"
              readOnly
              tabIndex={-1}
              aria-hidden="true"
              className="sr-only"
              value={email.trim()}
            />
          )}
          {noAccount && <Alert id="ba-no-account">{PASSWORD_LOGIN.noAccount}</Alert>}
          {step === "password" && (
            <PasswordField
              id="password"
              label={PASSWORD_LOGIN.passwordLabel}
              autoComplete="current-password"
              autoFocus
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              invalid={Boolean(error)}
              aria-describedby={error ? "ba-error" : undefined}
              showLabel={PASSWORD_LOGIN.show}
              hideLabel={PASSWORD_LOGIN.hide}
            />
          )}
          {step === "setup" && (
            <>
              <TextField
                id="dob"
                label={PASSWORD_LOGIN.dobLabel}
                type="date"
                autoComplete="off"
                autoFocus
                required
                value={dob}
                onChange={(e) => setDob(e.target.value)}
              />
              <TextField
                id="answer1"
                label={questions[0]}
                placeholder={PASSWORD_LOGIN.answerLabel}
                autoComplete="off"
                required
                value={answer1}
                onChange={(e) => setAnswer1(e.target.value)}
              />
              <TextField
                id="answer2"
                label={questions[1]}
                placeholder={PASSWORD_LOGIN.answerLabel}
                autoComplete="off"
                required
                value={answer2}
                onChange={(e) => setAnswer2(e.target.value)}
              />
              <PasswordField
                id="new-password"
                label={PASSWORD_LOGIN.newPasswordLabel}
                autoComplete="new-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                showLabel={PASSWORD_LOGIN.show}
                hideLabel={PASSWORD_LOGIN.hide}
              />
              <PasswordField
                id="repeat-password"
                label={PASSWORD_LOGIN.confirmPasswordLabel}
                autoComplete="new-password"
                required
                value={repeat}
                onChange={(e) => setRepeat(e.target.value)}
                invalid={Boolean(error)}
                aria-describedby={error ? "ba-error" : undefined}
                showLabel={PASSWORD_LOGIN.show}
                hideLabel={PASSWORD_LOGIN.hide}
              />
            </>
          )}
          {error && (
            <Alert id="ba-error">
              {error.text}
              {error.reference ? ` ${PASSWORD_LOGIN.reference(error.reference)}` : ""}
            </Alert>
          )}
        </div>
        {showButton && (
          <Button fullWidth type="submit" aria-disabled={busy}>
            {step === "email"
              ? PASSWORD_LOGIN.continue
              : step === "password"
                ? login.isPending
                  ? PASSWORD_LOGIN.submitting
                  : PASSWORD_LOGIN.submit
                : setPasswordCall.isPending || login.isPending
                  ? PASSWORD_LOGIN.setupSubmitting
                  : PASSWORD_LOGIN.setupSubmit}
          </Button>
        )}
      </form>
    </SignInLayout>
  );
}
