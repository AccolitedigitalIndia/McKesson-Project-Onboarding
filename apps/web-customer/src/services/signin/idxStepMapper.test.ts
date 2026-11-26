import type { IdxTransaction } from "@okta/okta-auth-js";
import { describe, expect, it } from "vitest";
import {
  IDX_AUTHENTICATOR,
  IDX_MESSAGE_KEYS,
  IDX_METHOD,
  IDX_REMEDIATION,
  mapIdxTransaction,
  verificationData,
} from "./idxStepMapper";

// Fixtures follow the auth-js 8.x step-mode transaction shape: `status`,
// `nextStep` (name + authenticator), `messages` and `context`. The remediation
// names and message keys come from the mapper's constants block, which the
// live spike (Task 0) must confirm.

type Fixture = {
  status?: string;
  step?: string;
  authenticator?: { key: string; profile?: Record<string, unknown> };
  messages?: { key: string; cls?: string }[];
  identifier?: string;
};

function tx({
  status = "PENDING",
  step,
  authenticator,
  messages = [],
  identifier = "amit.patel@patelophthalmology.com",
}: Fixture): IdxTransaction {
  return {
    status,
    nextStep: step ? { name: step, ...(authenticator && { authenticator }) } : undefined,
    messages: messages.map(({ key, cls = "ERROR" }) => ({
      message: "server text",
      class: cls,
      i18n: { key },
    })),
    neededToProceed: step ? [{ name: step }] : [],
    context: { user: { type: "object", value: { identifier } } },
    actions: {},
  } as unknown as IdxTransaction;
}

const PASSWORD = { key: IDX_AUTHENTICATOR.PASSWORD };
const EMAIL = { key: IDX_AUTHENTICATOR.EMAIL, profile: { email: "a***l@patelophthalmology.com" } };

describe("mapIdxTransaction", () => {
  it("identify_maps_to_email", () => {
    expect(mapIdxTransaction(tx({ step: IDX_REMEDIATION.IDENTIFY }))).toEqual({ step: "email" });
  });

  it("password_challenge_maps_to_password", () => {
    const result = mapIdxTransaction(
      tx({ step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, authenticator: PASSWORD }),
    );
    expect(result).toEqual({
      step: "password",
      maskedEmail: "a••••••@patelophthalmology.com",
      hasPasskey: false,
    });
  });

  it("email_challenge_maps_to_code", () => {
    const result = mapIdxTransaction(
      tx({ step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, authenticator: EMAIL }),
    );
    expect(result).toEqual({ step: "code", maskedEmail: "a***l@patelophthalmology.com" });
    expect(result.maxAttempts).toBeUndefined();

    // The other shapes auth-js produces for the same challenge must map the same.
    const expected = { step: "code", maskedEmail: "a***l@patelophthalmology.com" };
    const base = {
      status: "PENDING",
      messages: [],
      context: {
        user: { type: "object", value: { identifier: "amit.patel@patelophthalmology.com" } },
      },
      actions: {},
    };
    const relatesTo = { type: "object", value: EMAIL };
    const challenge = IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR;
    // Step-mode proceed after a successful call: GenericRemediator copies the
    // remediation, so the authenticator is on nextStep.relatesTo.
    expect(
      mapIdxTransaction({
        ...base,
        nextStep: { name: challenge, relatesTo },
        neededToProceed: [{ name: challenge, relatesTo }],
      } as unknown as IdxTransaction),
    ).toEqual(expected);
    // Resume (autoRemediate: false): no nextStep, only the raw remediation.
    expect(
      mapIdxTransaction({
        ...base,
        neededToProceed: [{ name: challenge, relatesTo }],
      } as unknown as IdxTransaction),
    ).toEqual(expected);
    // Resume where only the context names the authenticator.
    expect(
      mapIdxTransaction({
        ...base,
        neededToProceed: [{ name: challenge }],
        context: { ...base.context, currentAuthenticatorEnrollment: relatesTo },
      } as unknown as IdxTransaction),
    ).toEqual(expected);
  });

  it("wrong_password_maps_to_invalid_password", () => {
    const result = mapIdxTransaction(
      tx({
        step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
        authenticator: PASSWORD,
        messages: [{ key: IDX_MESSAGE_KEYS.INVALID_PASSWORD[0]! }],
      }),
    );
    expect(result).toMatchObject({ step: "password", error: "invalid_password" });
  });

  it("wrong_code_maps_to_invalid_code", () => {
    const result = mapIdxTransaction(
      tx({
        step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
        authenticator: EMAIL,
        messages: [{ key: IDX_MESSAGE_KEYS.INVALID_CODE[0]! }],
      }),
    );
    expect(result).toMatchObject({ step: "code", error: "invalid_code" });
    expect(result.maxAttempts).toBeUndefined();
  });

  it("expired_code_maps_to_code_expired", () => {
    const result = mapIdxTransaction(
      tx({
        step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
        authenticator: EMAIL,
        messages: [{ key: IDX_MESSAGE_KEYS.CODE_EXPIRED[0]! }],
      }),
    );
    expect(result).toMatchObject({ step: "code", error: "code_expired" });
  });

  it("locked_account_maps_to_locked", () => {
    // Okta ends the transaction (no remediations left) with a lockout message.
    const result = mapIdxTransaction(
      tx({ status: "TERMINAL", messages: [{ key: IDX_MESSAGE_KEYS.LOCKED[0]! }] }),
    );
    expect(result).toEqual({ step: "locked" });
  });

  it("unknown_remediation_maps_to_failed", () => {
    expect(mapIdxTransaction(tx({ step: "enroll-profile" }))).toEqual({ step: "failed" });
    // An unknown authenticator on a known remediation, an unknown error on a
    // known step, and statuses the mapper does not own all fail closed.
    expect(
      mapIdxTransaction(
        tx({
          step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
          authenticator: { key: "phone_number" },
        }),
      ),
    ).toEqual({ step: "failed" });
    expect(
      mapIdxTransaction(
        tx({
          step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
          authenticator: PASSWORD,
          messages: [{ key: "some.new.okta.error" }],
        }),
      ),
    ).toEqual({ step: "failed" });
    expect(mapIdxTransaction(tx({ status: "TERMINAL" }))).toEqual({ step: "failed" });
    expect(mapIdxTransaction(tx({ status: "SUCCESS" }))).toEqual({ step: "failed" });
    expect(mapIdxTransaction(tx({ status: "SOMETHING_NEW", step: "identify" }))).toEqual({
      step: "failed",
    });
  });
});

// Passkey-first fixtures (synthetic values; shapes per auth-js 8.x types:
// select-authenticator options carry the authenticator on `relatesTo`, the
// WebAuthn challenge carries `contextualData.challengeData`).
const SYNTHETIC_EMAIL = "user@example.com";
const WEBAUTHN = {
  key: IDX_AUTHENTICATOR.WEBAUTHN,
  id: "aut-synthetic-webauthn",
  contextualData: { challengeData: { challenge: "c3ludGhldGlj", userVerification: "preferred" } },
};
const WEBAUTHN_ENROLLMENT = {
  key: IDX_AUTHENTICATOR.WEBAUTHN,
  id: "aut-synthetic-webauthn",
  credentialId: "Y3JlZC1zeW50aGV0aWM",
};

function selectRemediation(keys: string[]) {
  return {
    name: IDX_REMEDIATION.SELECT_AUTHENTICATOR,
    value: [
      {
        name: "authenticator",
        options: keys.map((key) => ({ label: key, value: {}, relatesTo: { key } })),
      },
    ],
  };
}

const passkeyContext = {
  user: { type: "object", value: { identifier: SYNTHETIC_EMAIL } },
  // Enrolled, whether or not the policy offers it.
  authenticatorEnrollments: { type: "array", value: [WEBAUTHN_ENROLLMENT] },
};

function selectTx(keys: string[], messages: { key: string }[] = []): IdxTransaction {
  return {
    status: "PENDING",
    nextStep: { name: IDX_REMEDIATION.SELECT_AUTHENTICATOR },
    neededToProceed: [selectRemediation(keys)],
    messages: messages.map(({ key }) => ({ message: "x", class: "ERROR", i18n: { key } })),
    context: passkeyContext,
    actions: {},
  } as unknown as IdxTransaction;
}

function challengeTx(authenticator: object, selectable: string[]): IdxTransaction {
  const relatesTo = { type: "object", value: authenticator };
  return {
    status: "PENDING",
    nextStep: { name: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, authenticator },
    neededToProceed: [
      { name: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, relatesTo },
      ...(selectable.length ? [selectRemediation(selectable)] : []),
    ],
    messages: [],
    context: passkeyContext,
    actions: {},
  } as unknown as IdxTransaction;
}

const PASSKEY_STEP = {
  step: "passkey",
  maskedEmail: "u••••••@example.com",
  hasPasskey: true,
};

describe("mapIdxTransaction (passkey-first)", () => {
  it("webauthn_offered_after_identify_maps_to_passkey_step", () => {
    // Okta asks to choose, and the passkey is one of the choices.
    expect(
      mapIdxTransaction(selectTx([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN])),
    ).toEqual(PASSKEY_STEP);
    // Passkey is the only first factor offered.
    expect(mapIdxTransaction(selectTx([IDX_AUTHENTICATOR.WEBAUTHN]))).toEqual(PASSKEY_STEP);
    // Okta went straight to the WebAuthn challenge (current authenticator).
    expect(mapIdxTransaction(challengeTx(WEBAUTHN, [IDX_AUTHENTICATOR.PASSWORD]))).toEqual(
      PASSKEY_STEP,
    );
    // An error on the choice itself is not something the user can act on.
    expect(
      mapIdxTransaction(
        selectTx([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN], [{ key: "some.error" }]),
      ),
    ).toEqual({ step: "failed" });
  });

  it("passkey_not_offered_never_returns_passkey_step", () => {
    // A passkey is enrolled (context.authenticatorEnrollments) but the policy
    // does not offer it: never a passkey step.
    const shapes = [
      selectTx([IDX_AUTHENTICATOR.PASSWORD]),
      selectTx([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.EMAIL]),
      selectTx([IDX_AUTHENTICATOR.EMAIL]),
      challengeTx({ key: IDX_AUTHENTICATOR.PASSWORD }, [IDX_AUTHENTICATOR.PASSWORD]),
      challengeTx({ key: IDX_AUTHENTICATOR.PASSWORD }, []),
    ];
    for (const shape of shapes) {
      const result = mapIdxTransaction(shape);
      expect(result.step).not.toBe("passkey");
      expect(result.hasPasskey ?? false).toBe(false);
    }
    // After the password (password no longer offered), email plus passkey is
    // the second factor: not passkey-first (Task 3 owns that choice).
    expect(
      mapIdxTransaction(selectTx([IDX_AUTHENTICATOR.EMAIL, IDX_AUTHENTICATOR.WEBAUTHN])).step,
    ).not.toBe("passkey");
  });

  const webauthnWithError = (key: string, status = "PENDING") =>
    ({
      ...challengeTx(WEBAUTHN, [IDX_AUTHENTICATOR.PASSWORD]),
      status,
      messages: [{ message: "server text", class: "ERROR", i18n: { key } }],
    }) as unknown as IdxTransaction;

  it("known_passkey_rejection_key_maps_to_passkey_failed", () => {
    expect(mapIdxTransaction(webauthnWithError(IDX_MESSAGE_KEYS.PASSKEY_REJECTED[0]!))).toEqual({
      ...PASSKEY_STEP,
      error: "passkey_failed",
    });
  });

  it("unknown_webauthn_error_maps_to_failed", () => {
    // Not a retryable rejection we recognise (credential unknown, authenticator
    // disabled, policy denied, an unrecognised lockout): fail closed.
    expect(mapIdxTransaction(webauthnWithError("some.new.okta.error"))).toEqual({
      step: "failed",
    });
  });

  it("locked_account_on_passkey_challenge_maps_to_locked", () => {
    expect(mapIdxTransaction(webauthnWithError(IDX_MESSAGE_KEYS.LOCKED[0]!))).toEqual({
      step: "locked",
    });
    expect(mapIdxTransaction(webauthnWithError(IDX_MESSAGE_KEYS.LOCKED[0]!, "TERMINAL"))).toEqual({
      step: "locked",
    });
  });

  it("has_passkey_true_only_when_webauthn_offered", () => {
    const password = { key: IDX_AUTHENTICATOR.PASSWORD };
    expect(
      mapIdxTransaction(
        challengeTx(password, [IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN]),
      ),
    ).toEqual({ step: "password", maskedEmail: "u••••••@example.com", hasPasskey: true });
    expect(
      mapIdxTransaction(
        challengeTx(password, [IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.EMAIL]),
      ),
    ).toEqual({ step: "password", maskedEmail: "u••••••@example.com", hasPasskey: false });
    // Enrolled but not offered: false.
    expect(mapIdxTransaction(challengeTx(password, [])).hasPasskey).toBe(false);
  });
});

describe("verificationData", () => {
  const email = { id: "eae-synthetic-1", key: IDX_AUTHENTICATOR.EMAIL, type: "email" };
  const form = (options: { label: string; value: unknown }[]) => [
    {
      name: "authenticator",
      form: {
        value: [
          { name: "id", value: email.id },
          { name: "methodType", type: "string", options },
        ],
      },
    },
  ];

  it("falls back to the current enrollment when the remediation has no relatesTo", () => {
    const result = verificationData({
      neededToProceed: [
        {
          name: IDX_REMEDIATION.VERIFICATION_DATA,
          value: form([{ label: "Email", value: IDX_METHOD.EMAIL }]),
        },
      ],
      context: { currentAuthenticatorEnrollment: { type: "object", value: email } },
    } as unknown as IdxTransaction);
    expect(result).toEqual({
      authenticatorKey: IDX_AUTHENTICATOR.EMAIL,
      methodTypes: [IDX_METHOD.EMAIL],
    });
  });

  it("ignores methodType options whose value is not a string", () => {
    const result = verificationData({
      neededToProceed: [
        {
          name: IDX_REMEDIATION.VERIFICATION_DATA,
          relatesTo: { type: "object", value: email },
          value: form([{ label: "Email", value: { form: { value: [{ name: "email" }] } } }]),
        },
      ],
    } as unknown as IdxTransaction);
    expect(result).toEqual({ authenticatorKey: IDX_AUTHENTICATOR.EMAIL, methodTypes: [] });
    expect(result?.methodTypes).not.toContain(IDX_METHOD.EMAIL);
  });

  it("is undefined when there is no verification-data remediation", () => {
    expect(
      verificationData({ neededToProceed: [{ name: "identify" }] } as unknown as IdxTransaction),
    ).toBeUndefined();
  });
});
