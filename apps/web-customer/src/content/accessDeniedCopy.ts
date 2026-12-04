// The access-denied screen: the server refused a request from a signed-in user (Epic E5).
// Not the same as /no-access, which is "signed in, but not linked to a customer yet".

export const ACCESS_DENIED_SCREEN = {
  title: "You don't have access to this",
  body: "Your account isn't allowed to do that. If you think it should be, contact your McKesson representative and quote the reference below.",
  referenceLabel: "Reference",
  goBack: "Go back",
  signOut: "Sign out",
} as const;
