import { afterEach, describe, expect, it, vi } from "vitest";
import { createPasskey, getPasskey, PasskeyError } from "../webauthn";

const b64url = (s: string) => btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const buf = (s: string) => new TextEncoder().encode(s).buffer;

class FakePublicKeyCredential {
  constructor(
    readonly id: string,
    readonly rawId: ArrayBuffer,
    readonly response: Record<string, unknown>,
  ) {}
  readonly type = "public-key";
}

function install(credentials: Partial<CredentialsContainer>) {
  vi.stubGlobal("PublicKeyCredential", FakePublicKeyCredential);
  vi.stubGlobal("navigator", { credentials });
}

afterEach(() => vi.unstubAllGlobals());

describe("webauthn", () => {
  it("turns creation options into buffers and the result back into base64url JSON", async () => {
    let seen: PublicKeyCredentialCreationOptions | undefined;
    install({
      create: vi.fn(async (opts?: CredentialCreationOptions) => {
        seen = opts?.publicKey;
        return new FakePublicKeyCredential("cred-1", buf("raw"), {
          clientDataJSON: buf("client"),
          attestationObject: buf("att"),
          getTransports: () => ["internal"],
        }) as unknown as Credential;
      }),
    });
    const result = await createPasskey({
      challenge: b64url("challenge"),
      rp: { id: "localhost", name: "McKesson OnBoard" },
      user: { id: b64url("user-1"), name: "a@example.com", displayName: "A" },
      pubKeyCredParams: [{ type: "public-key", alg: -7 }],
    });
    expect(new TextDecoder().decode(seen!.challenge as ArrayBuffer)).toBe("challenge");
    expect(result).toMatchObject({
      id: "cred-1",
      rawId: b64url("raw"),
      response: { clientDataJSON: b64url("client"), attestationObject: b64url("att") },
    });
  });

  it("reports a cancelled prompt as 'cancelled'", async () => {
    install({
      get: vi.fn(async () => {
        throw new DOMException("cancelled", "NotAllowedError");
      }),
      create: vi.fn(),
    });
    await expect(getPasskey({ challenge: b64url("c") })).rejects.toMatchObject({
      kind: "cancelled",
    });
  });

  it("reports a browser without WebAuthn as 'unsupported'", async () => {
    vi.stubGlobal("PublicKeyCredential", undefined);
    await expect(getPasskey({ challenge: b64url("c") })).rejects.toBeInstanceOf(PasskeyError);
  });
});
