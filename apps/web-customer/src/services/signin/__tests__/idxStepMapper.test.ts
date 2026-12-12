import { PASSWORD_RULES } from "@mckesson/api-types";
import type { IdxTransaction } from "@okta/okta-auth-js";
import { describe, expect, it } from "vitest";
import {
  IDX_AUTHENTICATOR,
  IDX_MESSAGE_KEYS,
  IDX_METHOD,
  IDX_PASSWORD_RULE_KEYS,
  IDX_REMEDIATION,
  enrollingAuthenticatorKey,
  mapActivationTransaction,
  mapIdxTransaction,
  offeredAuthenticatorKeys,
  onEnrolment,
  passkeyActivationData,
  passkeyEnrolled,
  passwordEnrolled,
  verificationData,
} from "../idxStepMapper";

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

  it("an_unmasked_address_from_okta_is_masked_before_it_reaches_the_screen", () => {
    const result = mapIdxTransaction(
      tx({
        step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
        authenticator: {
          key: IDX_AUTHENTICATOR.EMAIL,
          profile: { email: "amit.patel@patelophthalmology.com" },
        },
      }),
    );
    expect(result).toEqual({ step: "code", maskedEmail: "a••••••@patelophthalmology.com" });
  });

  it("email_challenge_maps_to_code", () => {
    const result = mapIdxTransaction(
      tx({ step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, authenticator: EMAIL }),
    );
    expect(result).toEqual({ step: "code", maskedEmail: "a••••••@patelophthalmology.com" });
    expect(result.maxAttempts).toBeUndefined();

    // The other shapes auth-js produces for the same challenge must map the same.
    const expected = { step: "code", maskedEmail: "a••••••@patelophthalmology.com" };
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

  it("any_error_on_the_password_challenge_maps_to_invalid_password", () => {
    for (const key of ["errors.E0000004", "authfactor.challenge.verify_failed", ""]) {
      const result = mapIdxTransaction(
        tx({
          step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
          authenticator: PASSWORD,
          messages: [{ key }],
        }),
      );
      expect(result).toMatchObject({ step: "password", error: "invalid_password" });
    }
  });

  it("locked_on_the_password_challenge_is_still_locked", () => {
    const result = mapIdxTransaction(
      tx({
        step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
        authenticator: PASSWORD,
        messages: [{ key: IDX_MESSAGE_KEYS.LOCKED[0]! }],
      }),
    );
    expect(result).toEqual({ step: "locked" });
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
    // known step (not the password: any error there is a wrong password), and
    // statuses the mapper does not own all fail closed.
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
          authenticator: EMAIL,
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

// ---------------------------------------------------------------------------
// Activation (invitation link). Synthetic values only. Shapes follow the
// auth-js 8.x types: select-authenticator-enroll options carry the
// authenticator on `relatesTo`; enroll-authenticator carries it on the
// remediation's `relatesTo` (and `context.currentAuthenticator`).
// ---------------------------------------------------------------------------

const INVITEE = "invitee@example.com";

function enrollChoice(keys: string[], messages: object[] = []): IdxTransaction {
  return {
    status: "PENDING",
    neededToProceed: [
      {
        name: IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
        value: [
          {
            name: "authenticator",
            options: keys.map((key) => ({
              label: key,
              value: { form: { value: [{ name: "id", value: `aut-${key}` }] } },
              relatesTo: { key, id: `aut-${key}` },
            })),
          },
        ],
      },
    ],
    messages,
    context: { user: { type: "object", value: { identifier: INVITEE } } },
    actions: {},
  } as unknown as IdxTransaction;
}

function enrolling(authenticator: object, messages: object[] = []): IdxTransaction {
  const relatesTo = { type: "object", value: authenticator };
  return {
    status: "PENDING",
    neededToProceed: [{ name: IDX_REMEDIATION.ENROLL_AUTHENTICATOR, relatesTo }],
    messages,
    context: { user: { type: "object", value: { identifier: INVITEE } } },
    actions: {},
  } as unknown as IdxTransaction;
}

const errorMessage = (key: string) => ({ message: "server text", class: "ERROR", i18n: { key } });

describe("mapActivationTransaction", () => {
  it("enrol_choice_is_never_a_screen", () => {
    // There is no method choice: the transport picks password, passkey, then email itself.
    for (const keys of [
      [IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN],
      [IDX_AUTHENTICATOR.PASSWORD],
      [IDX_AUTHENTICATOR.EMAIL],
    ]) {
      expect(mapActivationTransaction(enrollChoice(keys))).toEqual({ step: "failed" });
    }
  });

  it("used_activation_token_maps_to_invitation_expired", () => {
    for (const key of IDX_MESSAGE_KEYS.ACTIVATION_TOKEN_INVALID) {
      // Ended, or still pending with the error attached: both are the expired screen.
      for (const status of ["TERMINAL", "PENDING"]) {
        expect(
          mapActivationTransaction({
            status,
            neededToProceed: [],
            messages: [errorMessage(key)],
            actions: {},
          } as unknown as IdxTransaction),
        ).toEqual({ step: "invitation_expired" });
      }
    }
    // Okta ignored the token and asks who the user is: the link identified no one.
    expect(mapActivationTransaction(tx({ step: IDX_REMEDIATION.IDENTIFY }))).toEqual({
      step: "invitation_expired",
    });
  });

  it("already_active_account_maps_to_existing_account", () => {
    // Okta asks to sign in (choose or answer an existing authenticator)
    // instead of to enrol: the account is already set up.
    expect(
      mapActivationTransaction(
        tx({ step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, authenticator: PASSWORD }),
      ),
    ).toEqual({ step: "existing_account", maskedEmail: "a••••••@patelophthalmology.com" });
    expect(
      mapActivationTransaction(
        tx({
          step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR,
          authenticator: { key: IDX_AUTHENTICATOR.WEBAUTHN },
        }),
      ),
    ).toMatchObject({ step: "existing_account" });
    expect(mapActivationTransaction(tx({ step: IDX_REMEDIATION.SELECT_AUTHENTICATOR }))).toEqual({
      step: "existing_account",
      maskedEmail: "a••••••@patelophthalmology.com",
    });
  });

  it("email_code_before_choice_maps_to_enroll_mfa", () => {
    const email = { key: IDX_AUTHENTICATOR.EMAIL, profile: { email: "i***e@example.com" } };
    expect(mapActivationTransaction(enrolling(email))).toEqual({
      step: "enroll_mfa",
      maskedEmail: "i••••••@example.com",
    });
    // Okta may challenge (not enrol) an email it already has: same screen.
    expect(
      mapActivationTransaction(
        tx({ step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, authenticator: EMAIL }),
      ),
    ).toEqual({ step: "enroll_mfa", maskedEmail: "a••••••@patelophthalmology.com" });
    // No masked address on the profile: masked from the identifier.
    expect(mapActivationTransaction(enrolling({ key: IDX_AUTHENTICATOR.EMAIL }))).toEqual({
      step: "enroll_mfa",
      maskedEmail: "i••••••@example.com",
    });
  });

  it("email_code_errors_map_to_enroll_mfa_errors_or_verification_locked", () => {
    const email = { key: IDX_AUTHENTICATOR.EMAIL };
    expect(
      mapActivationTransaction(enrolling(email, [errorMessage(IDX_MESSAGE_KEYS.INVALID_CODE[0])])),
    ).toMatchObject({ step: "enroll_mfa", error: "invalid_code" });
    expect(
      mapActivationTransaction(enrolling(email, [errorMessage(IDX_MESSAGE_KEYS.CODE_EXPIRED[0])])),
    ).toMatchObject({ step: "enroll_mfa", error: "code_expired" });
    expect(
      mapActivationTransaction({
        status: "TERMINAL",
        neededToProceed: [],
        messages: [errorMessage(IDX_MESSAGE_KEYS.LOCKED[0])],
        actions: {},
      } as unknown as IdxTransaction),
    ).toEqual({ step: "verification_locked" });
    // An error we do not know: failed.
    expect(mapActivationTransaction(enrolling(email, [errorMessage("x.unknown")]))).toEqual({
      step: "failed",
    });
  });

  it("enrolling_password_or_passkey_maps_to_create_steps", () => {
    expect(mapActivationTransaction(enrolling({ key: IDX_AUTHENTICATOR.PASSWORD }))).toEqual({
      step: "create_password",
    });
    // The pure map never carries passkey options (the transport adds them on
    // the method choice only, so a state read never caches them).
    expect(mapActivationTransaction(enrolling({ key: IDX_AUTHENTICATOR.WEBAUTHN }))).toEqual({
      step: "create_passkey",
    });
  });

  it("unrecognised_activation_state_fails_closed", () => {
    expect(mapActivationTransaction(tx({ step: "enroll-profile" }))).toEqual({ step: "failed" });
    expect(mapActivationTransaction(enrolling({ key: "phone_number" }))).toEqual({
      step: "failed",
    });
    expect(
      mapActivationTransaction(
        enrollChoice([IDX_AUTHENTICATOR.PASSWORD], [errorMessage("x.unknown")]),
      ),
    ).toEqual({ step: "failed" });
    expect(mapActivationTransaction(tx({ status: "TERMINAL" }))).toEqual({ step: "failed" });
  });

  it("passkey_rejected_returns_create_passkey_with_passkey_failed", () => {
    // Okta answers the passkey registration with the passkey enrolment again
    // plus an error. The rejection keys are unknown, so any error counts.
    const webauthn = { key: IDX_AUTHENTICATOR.WEBAUTHN };
    const rejected = (withChoice: boolean, key = "synthetic.passkey.rejected") => {
      const base = enrolling(webauthn, [errorMessage(key)]) as unknown as {
        neededToProceed: object[];
      };
      const choice = enrollChoice([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN]);
      return {
        ...base,
        neededToProceed: withChoice
          ? [...base.neededToProceed, ...choice.neededToProceed]
          : base.neededToProceed,
      } as unknown as IdxTransaction;
    };
    // The passkey step with the failure (2.10), with or without Okta's list beside it.
    for (const withChoice of [true, false]) {
      expect(mapActivationTransaction(rejected(withChoice))).toEqual({
        step: "create_passkey",
        error: "passkey_failed",
      });
    }
    expect(mapActivationTransaction(rejected(true, "another.synthetic.key"))).toEqual({
      step: "create_passkey",
      error: "passkey_failed",
    });
    // A lockout is still a lockout.
    expect(mapActivationTransaction(rejected(true, IDX_MESSAGE_KEYS.LOCKED[0]))).toEqual({
      step: "verification_locked",
    });
  });

  it("passkey_options_built_from_activation_data", () => {
    const activationData = {
      challenge: "Y2hhbGxlbmdlLXN5bnRoZXRpYw",
      rp: { name: "Example Org" },
      user: { id: "dXNlci1zeW50aGV0aWM", name: INVITEE, displayName: "Synthetic Invitee" },
      pubKeyCredParams: [{ type: "public-key", alg: -7 }],
    };
    const webauthn = { key: IDX_AUTHENTICATOR.WEBAUTHN, contextualData: { activationData } };
    expect(passkeyActivationData(enrolling(webauthn))).toEqual({
      activationData,
      enrollments: [],
    });
    // Not a passkey enrolment, or no usable activation data: nothing to build.
    expect(passkeyActivationData(enrolling({ key: IDX_AUTHENTICATOR.PASSWORD }))).toBeUndefined();
    expect(
      passkeyActivationData(enrolling({ key: IDX_AUTHENTICATOR.WEBAUTHN, contextualData: {} })),
    ).toBeUndefined();
    expect(
      passkeyActivationData(
        enrolling({
          key: IDX_AUTHENTICATOR.WEBAUTHN,
          contextualData: { activationData: { ...activationData, challenge: "" } },
        }),
      ),
    ).toBeUndefined();
  });

  it("enrolling_authenticator_key_and_enrol_options", () => {
    expect(enrollingAuthenticatorKey(enrolling({ key: IDX_AUTHENTICATOR.WEBAUTHN }))).toBe(
      IDX_AUTHENTICATOR.WEBAUTHN,
    );
    expect(enrollingAuthenticatorKey(enrollChoice([IDX_AUTHENTICATOR.PASSWORD]))).toBeUndefined();
    expect(
      offeredAuthenticatorKeys(
        enrollChoice([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN]),
        IDX_REMEDIATION.SELECT_AUTHENTICATOR_ENROLL,
      ),
    ).toEqual([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN]);
    // The sign-in default still reads select-authenticator-authenticate only.
    expect(offeredAuthenticatorKeys(enrollChoice([IDX_AUTHENTICATOR.PASSWORD]))).toEqual([]);
  });
});

// ---------------------------------------------------------------------------
// Activation, password path: the password, then the emailed code as MFA.
// ---------------------------------------------------------------------------

describe("mapActivationTransaction (password and email code)", () => {
  const passwordAuthenticator = { key: IDX_AUTHENTICATOR.PASSWORD };

  it("okta_policy_rejection_keeps_create_password_with_error", () => {
    const [lengthKey, uppercaseKey] = Object.keys(IDX_PASSWORD_RULE_KEYS);
    const result = mapActivationTransaction(
      enrolling(passwordAuthenticator, [
        errorMessage(IDX_MESSAGE_KEYS.PASSWORD_POLICY[0]),
        errorMessage(uppercaseKey!),
        errorMessage(lengthKey!),
      ]),
    );
    // Rule ids in the screen's order, each once.
    const expected = PASSWORD_RULES.map((rule) => rule.id).filter((id) =>
      [IDX_PASSWORD_RULE_KEYS[lengthKey!], IDX_PASSWORD_RULE_KEYS[uppercaseKey!]].includes(id),
    );
    expect(result).toEqual({
      step: "create_password",
      error: "password_policy",
      failedRules: expected,
    });
    // Every rule key maps to a rule the screen knows.
    const known: string[] = PASSWORD_RULES.map((rule) => rule.id);
    for (const ruleId of Object.values(IDX_PASSWORD_RULE_KEYS)) {
      expect(known).toContain(ruleId);
    }
  });

  it("unmapped_policy_rejection_keeps_create_password_with_empty_failed_rules", () => {
    expect(
      mapActivationTransaction(
        enrolling(passwordAuthenticator, [errorMessage(IDX_MESSAGE_KEYS.PASSWORD_POLICY[0])]),
      ),
    ).toEqual({ step: "create_password", error: "password_policy", failedRules: [] });
    // An error we do not know on the password: Okta's own text, on the same screen.
    expect(
      mapActivationTransaction(enrolling(passwordAuthenticator, [errorMessage("x.unknown")])),
    ).toEqual({
      step: "create_password",
      error: "password_rejected",
      errorMessage: "server text",
    });
    // An unknown error with no text to show: failed, not a silent retry.
    expect(
      mapActivationTransaction(
        enrolling(passwordAuthenticator, [
          { class: "ERROR", i18n: { key: "x.unknown" } },
          { class: "ERROR", message: "   ", i18n: { key: "x.other" } },
        ]),
      ),
    ).toEqual({ step: "failed" });
  });

  it("after_password_and_passkey_the_email_code_is_enroll_mfa", () => {
    const email = { key: IDX_AUTHENTICATOR.EMAIL, profile: { email: "i***e@example.com" } };
    // After the password and passkey the email code is step 3 of 3.
    expect(mapActivationTransaction(enrolling(email), { setupDone: true })).toEqual({
      step: "enroll_mfa",
      maskedEmail: "i••••••@example.com",
    });
    // Okta may challenge (not enrol) an email it already has: same screen.
    expect(
      mapActivationTransaction(
        tx({ step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, authenticator: EMAIL }),
        { setupDone: true },
      ),
    ).toEqual({ step: "enroll_mfa", maskedEmail: "a••••••@patelophthalmology.com" });
    // A password Okta already lists as enrolled counts as set (reload).
    const withPassword = {
      ...enrolling(email),
      context: {
        user: { type: "object", value: { identifier: INVITEE } },
        authenticatorEnrollments: { type: "array", value: [{ key: IDX_AUTHENTICATOR.PASSWORD }] },
      },
    } as unknown as IdxTransaction;
    expect(passwordEnrolled(withPassword)).toBe(true);
    expect(passwordEnrolled(enrolling(email))).toBe(false);
  });

  it("wrong_email_code_keeps_enroll_mfa_with_error", () => {
    const email = { key: IDX_AUTHENTICATOR.EMAIL };
    const second = { setupDone: true };
    expect(
      mapActivationTransaction(
        enrolling(email, [errorMessage(IDX_MESSAGE_KEYS.INVALID_CODE[0])]),
        second,
      ),
    ).toEqual({ step: "enroll_mfa", maskedEmail: "i••••••@example.com", error: "invalid_code" });
    expect(
      mapActivationTransaction(
        enrolling(email, [errorMessage(IDX_MESSAGE_KEYS.CODE_EXPIRED[0])]),
        second,
      ),
    ).toMatchObject({ step: "enroll_mfa", error: "code_expired" });
    expect(mapActivationTransaction(enrolling(email, [errorMessage("x.unknown")]), second)).toEqual(
      { step: "failed" },
    );
  });

  it("too_many_wrong_codes_maps_to_verification_locked_in_the_second_step_too", () => {
    // Locked in either code step: the invitation is disabled (the expired page).
    for (const status of ["TERMINAL", "PENDING"]) {
      expect(
        mapActivationTransaction(
          {
            status,
            neededToProceed: [],
            messages: [errorMessage(IDX_MESSAGE_KEYS.LOCKED[0])],
            actions: {},
          } as unknown as IdxTransaction,
          { setupDone: true },
        ),
      ).toEqual({ step: "verification_locked" });
    }
  });

  it("after_setup_anything_but_the_email_code_fails_closed", () => {
    const second = { setupDone: true };
    // Never back to an enrolment or a sign-in screen once the password and passkey are done.
    expect(
      mapActivationTransaction(
        enrollChoice([IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.WEBAUTHN]),
        second,
      ),
    ).toEqual({ step: "failed" });
    expect(
      mapActivationTransaction(tx({ step: IDX_REMEDIATION.SELECT_AUTHENTICATOR }), second),
    ).toEqual({ step: "failed" });
    expect(mapActivationTransaction(enrolling(passwordAuthenticator), second)).toEqual({
      step: "failed",
    });
    expect(
      mapActivationTransaction(enrolling({ key: IDX_AUTHENTICATOR.WEBAUTHN }), second),
    ).toEqual({ step: "failed" });
  });
});

describe("mapActivationTransaction (password path, fix round 1)", () => {
  const withEnrollments = (base: IdxTransaction, keys: string[]) =>
    ({
      ...base,
      context: {
        user: { type: "object", value: { identifier: INVITEE } },
        authenticatorEnrollments: { type: "array", value: keys.map((key) => ({ key })) },
      },
    }) as unknown as IdxTransaction;
  const active = [IDX_AUTHENTICATOR.PASSWORD, IDX_AUTHENTICATOR.EMAIL];

  it("password_rejection_with_unknown_or_prototype_keys_shows_oktas_text_not_a_rule", () => {
    const password = { key: IDX_AUTHENTICATOR.PASSWORD };
    const shown = {
      step: "create_password",
      error: "password_rejected",
      errorMessage: "server text",
    };
    // Object prototype names are not Okta rule keys: never read as a policy rule.
    for (const key of ["constructor", "toString", "__proto__", "hasOwnProperty"]) {
      expect(mapActivationTransaction(enrolling(password, [errorMessage(key)]))).toEqual(shown);
    }
    // A policy key next to an error we do not know: the unknown one's text is shown.
    expect(
      mapActivationTransaction(
        enrolling(password, [
          errorMessage(IDX_MESSAGE_KEYS.PASSWORD_POLICY[0]),
          errorMessage("x.unknown"),
        ]),
      ),
    ).toEqual(shown);
  });

  it.each([
    ["a policy error", IDX_MESSAGE_KEYS.PASSWORD_POLICY[0]],
    ["an error we do not know", "x.unknown"],
  ])("used_too_recently_wins_next_to_%s", (_label, other) => {
    const password = { key: IDX_AUTHENTICATOR.PASSWORD };
    for (const reused of IDX_MESSAGE_KEYS.PASSWORD_REUSED) {
      expect(
        mapActivationTransaction(enrolling(password, [errorMessage(other), errorMessage(reused)])),
      ).toEqual({ step: "create_password", error: "password_reused" });
    }
  });

  it("an_overlong_okta_text_is_cut_to_200_characters", () => {
    const long = { class: "ERROR", message: "x".repeat(500), i18n: { key: "x.unknown" } };
    const result = mapActivationTransaction(enrolling({ key: IDX_AUTHENTICATOR.PASSWORD }, [long]));
    expect(result.errorMessage).toHaveLength(200);
  });

  it("on_enrolment_only_for_enrolment_steps_never_sign_in_steps", () => {
    const email = { key: IDX_AUTHENTICATOR.EMAIL };
    expect(onEnrolment(withEnrollments(enrolling(email), active))).toBe(true);
    expect(onEnrolment(enrolling({ key: IDX_AUTHENTICATOR.WEBAUTHN }))).toBe(true);
    expect(onEnrolment(enrollChoice([IDX_AUTHENTICATOR.EMAIL, IDX_AUTHENTICATOR.WEBAUTHN]))).toBe(
      true,
    );
    // Sign-in steps of an already-active user are never part of the enrolment.
    expect(
      onEnrolment(withEnrollments(tx({ step: IDX_REMEDIATION.SELECT_AUTHENTICATOR }), active)),
    ).toBe(false);
    for (const authenticator of [PASSWORD, EMAIL, { key: IDX_AUTHENTICATOR.WEBAUTHN }]) {
      expect(
        onEnrolment(
          withEnrollments(
            tx({ step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, authenticator }),
            active,
          ),
        ),
      ).toBe(false);
    }
    // The already-active map is unchanged: existing_account.
    expect(
      mapActivationTransaction(
        withEnrollments(
          tx({ step: IDX_REMEDIATION.CHALLENGE_AUTHENTICATOR, authenticator: PASSWORD }),
          active,
        ),
      ),
    ).toMatchObject({ step: "existing_account" });
  });

  it("passkey_enrolled_reads_okta_enrolments", () => {
    const email = { key: IDX_AUTHENTICATOR.EMAIL };
    expect(passkeyEnrolled(withEnrollments(enrolling(email), active))).toBe(false);
    expect(
      passkeyEnrolled(withEnrollments(enrolling(email), [...active, IDX_AUTHENTICATOR.WEBAUTHN])),
    ).toBe(true);
    expect(passkeyEnrolled(enrolling(email))).toBe(false);
  });
});
