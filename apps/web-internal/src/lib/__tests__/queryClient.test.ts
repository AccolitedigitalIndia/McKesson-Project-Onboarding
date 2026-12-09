import { afterEach, describe, expect, it, vi } from "vitest";
import { queryClient, setSessionExpiredHandler } from "../queryClient";

// A 401 on any call ends the session in this app: cached data is dropped and the person goes
// to sign in.

class HttpError extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`);
  }
}

afterEach(() => {
  queryClient.clear();
  setSessionExpiredHandler(() => {});
});

async function settle(): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, 0));
}

describe("an expired session (401)", () => {
  it("drops everything cached and goes to sign in, from a query", async () => {
    const toSignIn = vi.fn();
    setSessionExpiredHandler(toSignIn);
    queryClient.setQueryData(["staff", "queue", "onboarding.team_lead"], { cases: ["c1"] });
    await queryClient
      .fetchQuery({
        queryKey: ["staff", "notifications"],
        queryFn: () => Promise.reject(new HttpError(401)),
      })
      .catch(() => {});
    await settle();
    expect(toSignIn).toHaveBeenCalledTimes(1);
    expect(queryClient.getQueryData(["staff", "queue", "onboarding.team_lead"])).toBeUndefined();
  });

  it("does the same from an action", async () => {
    const toSignIn = vi.fn();
    setSessionExpiredHandler(toSignIn);
    queryClient.setQueryData(["staff", "queue", "sales.account_manager"], { cases: ["c14"] });
    const mutation = queryClient
      .getMutationCache()
      .build(queryClient, { mutationFn: () => Promise.reject(new HttpError(401)) });
    await mutation.execute(undefined).catch(() => {});
    await settle();
    expect(toSignIn).toHaveBeenCalledTimes(1);
    expect(queryClient.getQueryData(["staff", "queue", "sales.account_manager"])).toBeUndefined();
  });

  it("leaves other failures alone", async () => {
    const toSignIn = vi.fn();
    setSessionExpiredHandler(toSignIn);
    queryClient.setQueryData(["staff", "queue", "onboarding.team_lead"], { cases: ["c1"] });
    await queryClient
      .fetchQuery({
        queryKey: ["staff", "notifications"],
        queryFn: () => Promise.reject(new HttpError(403)),
      })
      .catch(() => {});
    await settle();
    expect(toSignIn).not.toHaveBeenCalled();
    expect(queryClient.getQueryData(["staff", "queue", "onboarding.team_lead"])).toBeDefined();
  });
});
