import type { CDPSession, Page } from "@playwright/test";

// A virtual passkey authenticator (Chromium's WebAuthn DevTools domain), so the
// browser can create and use passkeys in a test without a real device.
//
//   userVerifies: true  -> the "face/fingerprint/PIN" check passes and the
//                          passkey is created.
//   userVerifies: false -> the check fails, which the browser reports the same
//                          way as the user cancelling the prompt.
//
// The passkeys live in memory only. To use a passkey created in one test from
// another (a fresh browser), read it with getPasskeys() and load it into the
// other browser's authenticator with addPasskeys().

export interface VirtualAuthenticator {
  cdp: CDPSession;
  authenticatorId: string;
}

// The shape Chromium returns and accepts (WebAuthn.Credential); opaque to the specs.
export type VirtualPasskey = Record<string, unknown>;

export async function addVirtualAuthenticator(
  page: Page,
  { userVerifies = true }: { userVerifies?: boolean } = {},
): Promise<VirtualAuthenticator> {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  const { authenticatorId } = await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: userVerifies,
      automaticPresenceSimulation: true,
    },
  });
  return { cdp, authenticatorId };
}

/** The passkeys this authenticator holds (created during the test). */
export async function getPasskeys(auth: VirtualAuthenticator): Promise<VirtualPasskey[]> {
  const { credentials } = await auth.cdp.send("WebAuthn.getCredentials", {
    authenticatorId: auth.authenticatorId,
  });
  return credentials as unknown as VirtualPasskey[];
}

/** Loads passkeys read with getPasskeys() into another browser's authenticator. */
export async function addPasskeys(
  auth: VirtualAuthenticator,
  passkeys: VirtualPasskey[],
): Promise<void> {
  for (const credential of passkeys) {
    await auth.cdp.send("WebAuthn.addCredential", {
      authenticatorId: auth.authenticatorId,
      credential: credential as never,
    });
  }
}
