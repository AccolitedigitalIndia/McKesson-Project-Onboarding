import type { Page } from "@playwright/test";

// A virtual passkey authenticator (Chromium's WebAuthn DevTools domain), so the
// browser can create and use passkeys in a test without a real device.
//
//   userVerifies: true  -> the "face/fingerprint/PIN" check passes and the
//                          passkey is created.
//   userVerifies: false -> the check fails, which the browser reports the same
//                          way as the user cancelling the prompt.
export async function addVirtualAuthenticator(
  page: Page,
  { userVerifies = true }: { userVerifies?: boolean } = {},
): Promise<void> {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: userVerifies,
      automaticPresenceSimulation: true,
    },
  });
}
