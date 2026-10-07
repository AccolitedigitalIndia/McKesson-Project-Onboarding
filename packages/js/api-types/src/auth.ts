import { z } from "zod";

// aud is optional: WorkOS access tokens omit it entirely; some Supabase
// configs emit aud: "authenticated". Keep it optional so this schema works
// as a forward-compatible shape across IdPs.
export const OktaJWTClaimsSchema = z.object({
  iss: z.string(),
  sub: z.string(),
  aud: z.string().optional(),
  exp: z.number(),
  iat: z.number(),
  groups: z.array(z.string()),
  email: z.string().email(),
  org_id: z.string(),
});

export type OktaJWTClaims = z.infer<typeof OktaJWTClaimsSchema>;

export interface AuthContext {
  userId: string;
  orgId: string;
  email: string;
  groups: string[];
}

export function parseOktaJWT(token: string): AuthContext {
  const parts = token.split(".");
  if (parts.length !== 3) {
    throw new Error("Invalid JWT format");
  }

  const payload = JSON.parse(
    typeof atob === "function"
      ? atob(parts[1].replace(/-/g, "+").replace(/_/g, "/"))
      : Buffer.from(parts[1], "base64url").toString("utf-8"),
  );

  const claims = OktaJWTClaimsSchema.parse(payload);

  return {
    userId: claims.sub,
    orgId: claims.org_id,
    email: claims.email,
    groups: claims.groups,
  };
}
