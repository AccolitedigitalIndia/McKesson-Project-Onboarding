import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  QueueApiError,
  UNREADABLE_RESPONSE,
  useCaseAction,
  useChooseView,
  useRoleQueue,
} from "../queueApi";

function wrapper() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
}

function respond(status: number, body?: unknown) {
  // A fresh Response per call: a body can be read once, and the hooks retry server errors.
  return vi.fn().mockImplementation(() =>
    Promise.resolve(
      new Response(body === undefined ? null : JSON.stringify(body), {
        status,
        headers: { "content-type": "application/json" },
      }),
    ),
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("queue API", () => {
  it("asks for the queue with no role in the request and reports the API's detail and reference", async () => {
    const fetchMock = respond(503, { error: { code: "x", message: "y", reference: "MCK-1234" } });
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useRoleQueue("credit.specialist"), {
      wrapper: wrapper(),
    });
    await waitFor(() => expect(result.current.isError).toBe(true), { timeout: 6000 });
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/queue");
    expect(result.current.error).toBeInstanceOf(QueueApiError);
    expect(result.current.error?.status).toBe(503);
    expect(result.current.error?.reference).toBe("MCK-1234");
  });

  it("a body that does not match the contract is not mistaken for a network failure", async () => {
    const fetchMock = respond(200, { not: "a queue" });
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useRoleQueue("gpo.specialist"), { wrapper: wrapper() });
    await waitFor(() => expect(result.current.isError).toBe(true), { timeout: 6000 });
    expect(result.current.error?.status).toBe(UNREADABLE_RESPONSE);
    expect(fetchMock).toHaveBeenCalledTimes(1); // not retried: asking again changes nothing
  });

  it("turns a network failure into status 0", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    const { result } = renderHook(() => useRoleQueue("gpo.specialist"), { wrapper: wrapper() });
    await waitFor(() => expect(result.current.isError).toBe(true), { timeout: 8000 });
    expect(result.current.error?.status).toBe(0);
  }, 10_000);

  it("does not ask without a role", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderHook(() => useRoleQueue(null), { wrapper: wrapper() });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("posts actions to the case's path and keeps a 409's detail", async () => {
    const fetchMock = respond(409, { detail: "not_allowed_now" });
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useCaseAction(), { wrapper: wrapper() });
    await act(async () => {
      await result.current
        .mutateAsync({ kind: "assign", caseId: "c13", ownerId: "stf-avery" })
        .catch(() => {});
    });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/cases/c13/assign");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ ownerId: "stf-avery" });
    await waitFor(() => expect(result.current.error?.detail).toBe("not_allowed_now"));
  });

  it("reads the assign answer (caseId, ownerId)", async () => {
    vi.stubGlobal("fetch", respond(200, { caseId: "c13", ownerId: "stf-avery" }));
    const { result } = renderHook(() => useCaseAction(), { wrapper: wrapper() });
    let assigned: unknown;
    await act(async () => {
      assigned = await result.current.mutateAsync({
        kind: "assign",
        caseId: "c13",
        ownerId: "stf-avery",
      });
    });
    expect(assigned).toEqual({ caseId: "c13", ownerId: "stf-avery" });
  });
});

describe("choosing the dashboard role", () => {
  it("sends the role in the body of PUT /api/me/view, never in the address", async () => {
    const fetchMock = respond(200, { role: "onboarding.specialist" });
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useChooseView(), { wrapper: wrapper() });
    await act(async () => result.current.mutateAsync("onboarding.specialist"));
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/me/view");
    expect(init.method).toBe("PUT");
    expect(JSON.parse(String(init.body))).toEqual({ role: "onboarding.specialist" });
  });

  it("reports a refusal with the API's detail", async () => {
    vi.stubGlobal("fetch", respond(403, { detail: "role_not_permitted" }));
    const { result } = renderHook(() => useChooseView(), { wrapper: wrapper() });
    await act(async () => {
      await result.current.mutateAsync("bd.sales_ae").catch(() => {});
    });
    await waitFor(() => expect(result.current.error?.status).toBe(403));
    expect(result.current.error?.detail).toBe("role_not_permitted");
  });
});
