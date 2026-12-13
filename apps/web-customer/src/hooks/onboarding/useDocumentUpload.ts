import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import type { DocumentUploadStatus } from "@mckesson/api-types";
import { fetchDocumentStatus, uploadDocument, type ApiError } from "../../services/onboardingApi";
import { onboardingKeys } from "./queryKeys";

// Composes with the wire-format union so the two never diverge.
export type UploadPhase = "idle" | "uploading" | "error" | DocumentUploadStatus;

export interface DocumentUploadState {
  phase: UploadPhase;
  fileName?: string;
  /** 0–100. Simulated during upload (Fetch API provides no upload-progress stream). */
  progress: number;
  issues: string[];
  uploadId?: string;
  error?: string;
}

const INITIAL_STATE: DocumentUploadState = {
  phase: "idle",
  progress: 0,
  issues: [],
};

const MAX_FILE_BYTES = 10_000_000; // 10 MB — mirrors backend _MAX_BYTES
const MAX_POLL_ATTEMPTS = 15; // 30 s at 2 s interval
const POLL_INTERVAL_MS = 2_000;
const PROGRESS_TICK_MS = 200;
const PROGRESS_CRAWL_TARGET = 90; // fake ceiling while upload is in-flight

function isTerminal(phase: UploadPhase): boolean {
  return phase === "ready" || phase === "issues_detected" || phase === "error";
}

export function useDocumentUpload(customerId: string) {
  const [state, setState] = useState<DocumentUploadState>(INITIAL_STATE);
  const [pollCount, setPollCount] = useState(0);

  // Held in a ref so the interval can be cleared synchronously inside mutation
  // callbacks without causing an extra re-render.
  const progressIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // Clear on unmount — prevents setState calls on an unmounted component
  // and avoids timer leaks during route transitions.
  useEffect(() => {
    return () => {
      if (progressIntervalRef.current !== null) {
        clearInterval(progressIntervalRef.current);
      }
    };
  }, []);

  function clearProgressInterval() {
    if (progressIntervalRef.current !== null) {
      clearInterval(progressIntervalRef.current);
      progressIntervalRef.current = null;
    }
  }

  // ---------------------------------------------------------------------------
  // Upload mutation
  // ---------------------------------------------------------------------------

  const { mutate } = useMutation<
    Awaited<ReturnType<typeof uploadDocument>>,
    ApiError,
    { file: File; customerId: string }
  >({
    mutationFn: ({ file, customerId: cid }) => uploadDocument(file, cid),
    onSuccess: (data) => {
      clearProgressInterval();
      setState((prev) => ({
        ...prev,
        phase: "accepted",
        uploadId: data.uploadId,
        progress: 100,
      }));
      setPollCount(0);
    },
    onError: (err) => {
      clearProgressInterval();
      setState((prev) => ({
        ...prev,
        phase: "error",
        error: err.message,
      }));
    },
  });

  // ---------------------------------------------------------------------------
  // Status polling — enabled once we have an uploadId and phase is not terminal
  // ---------------------------------------------------------------------------

  const pollingEnabled = !!state.uploadId && !isTerminal(state.phase);

  const { data: pollData, isError: isPollError } = useQuery({
    queryKey: onboardingKeys.documentStatus(state.uploadId ?? ""),
    queryFn: () => fetchDocumentStatus(state.uploadId!),
    enabled: pollingEnabled,
    staleTime: 0,
    // Callback form evaluated after every fetch — stops polling once the
    // server returns a terminal status or the attempt budget is exhausted.
    refetchInterval: (query) => {
      const s = query.state.data?.status;
      if (s === "ready" || s === "issues_detected") return false;
      if (pollCount >= MAX_POLL_ATTEMPTS) return false;
      return POLL_INTERVAL_MS;
    },
  });

  // Sync poll data → local phase/issues.
  useEffect(() => {
    if (!pollData) return;
    setPollCount((c) => c + 1);
    setState((prev) => {
      if (isTerminal(prev.phase)) return prev;
      return { ...prev, phase: pollData.status, issues: pollData.issues };
    });
  }, [pollData]);

  // Poll errors (404 on TTL expiry, backend restart) must be terminal to
  // prevent indefinite polling on a stale uploadId.
  useEffect(() => {
    if (!isPollError) return;
    setState((prev) => {
      if (isTerminal(prev.phase)) return prev;
      return { ...prev, phase: "error", error: "Upload status unavailable" };
    });
  }, [isPollError]);

  // Attempt budget exhausted — surface an error so the user can retry.
  useEffect(() => {
    if (pollCount < MAX_POLL_ATTEMPTS) return;
    setState((prev) => {
      if (isTerminal(prev.phase)) return prev;
      return { ...prev, phase: "error", error: "Upload verification timed out" };
    });
  }, [pollCount]);

  // ---------------------------------------------------------------------------
  // Public API
  // ---------------------------------------------------------------------------

  function uploadFile(file: File) {
    // Client-side size guard — avoids a wasted round-trip for oversized files.
    if (file.size > MAX_FILE_BYTES) {
      setState({
        phase: "error",
        fileName: file.name,
        progress: 0,
        issues: [],
        error: "File must be under 10 MB",
      });
      return;
    }

    clearProgressInterval();
    setPollCount(0);
    setState({ phase: "uploading", fileName: file.name, progress: 0, issues: [] });

    // Crawl fake progress toward PROGRESS_CRAWL_TARGET while the POST is
    // in-flight. Cleared synchronously in onSuccess/onError before the 100%
    // snap so the two updates never race.
    progressIntervalRef.current = setInterval(() => {
      setState((prev) => {
        if (prev.phase !== "uploading") return prev;
        const next = Math.min(prev.progress + 5, PROGRESS_CRAWL_TARGET);
        return { ...prev, progress: next };
      });
    }, PROGRESS_TICK_MS);

    mutate({ file, customerId });
  }

  function reset() {
    clearProgressInterval();
    setPollCount(0);
    setState(INITIAL_STATE);
  }

  // TODO(H1): persist uploadId to onboardingDraft store or TQ cache so
  // polling survives navigation away from the upload page and back.

  return { state, uploadFile, reset };
}
