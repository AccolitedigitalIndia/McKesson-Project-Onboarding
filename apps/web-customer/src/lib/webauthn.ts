// Browser side of passkeys (WebAuthn). The server sends options as JSON with
// binary values base64url-encoded; this turns them into the ArrayBuffers the
// browser API wants, runs the ceremony, and encodes the result back to JSON.
// The server (the identity provider in production) verifies everything.

export type PasskeyFailure = "unsupported" | "cancelled" | "failed";

export class PasskeyError extends Error {
  constructor(readonly kind: PasskeyFailure) {
    super(`passkey ${kind}`);
  }
}

function fromB64url(value: string): ArrayBuffer {
  const b64 = value
    .replace(/-/g, "+")
    .replace(/_/g, "/")
    .padEnd(Math.ceil(value.length / 4) * 4, "=");
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes.buffer;
}

function toB64url(buffer: ArrayBuffer | null | undefined): string | null {
  if (!buffer) return null;
  const bytes = new Uint8Array(buffer);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function passkeysSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.PublicKeyCredential === "function" &&
    typeof navigator.credentials?.create === "function"
  );
}

type Json = Record<string, unknown>;

function credentialList(list: unknown): PublicKeyCredentialDescriptor[] {
  if (!Array.isArray(list)) return [];
  return list
    .filter((c): c is Json => typeof c === "object" && c !== null && typeof c.id === "string")
    .map((c) => ({ type: "public-key", id: fromB64url(String(c.id)) }));
}

function classify(err: unknown): PasskeyError {
  const name = err instanceof DOMException ? err.name : "";
  if (name === "NotAllowedError" || name === "AbortError") return new PasskeyError("cancelled");
  if (name === "NotSupportedError" || name === "SecurityError")
    return new PasskeyError("unsupported");
  return new PasskeyError("failed");
}

// 2.7: create a passkey from the server's creation options.
export async function createPasskey(options: Json, signal?: AbortSignal): Promise<Json> {
  if (!passkeysSupported()) throw new PasskeyError("unsupported");
  let publicKey: PublicKeyCredentialCreationOptions;
  try {
    publicKey = creationOptions(options);
  } catch {
    throw new PasskeyError("failed"); // malformed options from the server
  }
  let cred: Credential | null;
  try {
    cred = await navigator.credentials.create({ publicKey, signal });
  } catch (err) {
    throw classify(err);
  }
  if (!(cred instanceof PublicKeyCredential)) throw new PasskeyError("failed");
  const response = cred.response as AuthenticatorAttestationResponse;
  return {
    id: cred.id,
    rawId: toB64url(cred.rawId),
    type: cred.type,
    response: {
      clientDataJSON: toB64url(response.clientDataJSON),
      attestationObject: toB64url(response.attestationObject),
      transports: response.getTransports?.() ?? [],
    },
  };
}

function creationOptions(options: Json): PublicKeyCredentialCreationOptions {
  const user = options.user as Json;
  if (!user || typeof user !== "object") throw new Error("missing user");
  return {
    challenge: fromB64url(String(options.challenge)),
    rp: options.rp as PublicKeyCredentialRpEntity,
    user: {
      id: fromB64url(String(user.id)),
      name: String(user.name),
      displayName: String(user.displayName),
    },
    pubKeyCredParams: options.pubKeyCredParams as PublicKeyCredentialParameters[],
    authenticatorSelection: options.authenticatorSelection as AuthenticatorSelectionCriteria,
    excludeCredentials: credentialList(options.excludeCredentials),
    attestation: (options.attestation as AttestationConveyancePreference) ?? "none",
    timeout: Number(options.timeout ?? 60000),
  };
}

// 3.3: sign in with a passkey from the server's request options.
export async function getPasskey(options: Json, signal?: AbortSignal): Promise<Json> {
  if (!passkeysSupported()) throw new PasskeyError("unsupported");
  let publicKey: PublicKeyCredentialRequestOptions;
  try {
    publicKey = {
      challenge: fromB64url(String(options.challenge)),
      rpId: options.rpId ? String(options.rpId) : undefined,
      allowCredentials: credentialList(options.allowCredentials),
      userVerification: (options.userVerification as UserVerificationRequirement) ?? "required",
      timeout: Number(options.timeout ?? 60000),
    };
  } catch {
    throw new PasskeyError("failed"); // malformed options from the server
  }
  let cred: Credential | null;
  try {
    cred = await navigator.credentials.get({ publicKey, signal });
  } catch (err) {
    throw classify(err);
  }
  if (!(cred instanceof PublicKeyCredential)) throw new PasskeyError("failed");
  const response = cred.response as AuthenticatorAssertionResponse;
  return {
    id: cred.id,
    rawId: toB64url(cred.rawId),
    type: cred.type,
    response: {
      clientDataJSON: toB64url(response.clientDataJSON),
      authenticatorData: toB64url(response.authenticatorData),
      signature: toB64url(response.signature),
      userHandle: toB64url(response.userHandle),
    },
  };
}
