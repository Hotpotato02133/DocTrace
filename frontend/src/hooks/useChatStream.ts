import { useCallback, useRef, useState } from "react";
import { streamChat } from "../lib/api";
import type { ChatDoneEvent } from "../types/api";

/** The question being answered, and the conversation it was asked in. */
export interface PendingTurn {
  conversationId: string;
  question: string;
}

interface UseChatStreamOptions {
  onDone?: (result: ChatDoneEvent, turn: PendingTurn) => void;
  onError?: (message: string, turn: PendingTurn) => void;
}

/**
 * Drives POST /api/chat/stream. `streamingText` is the full answer-so-far on
 * every `delta` event (not a token to append) — the backend's on_delta
 * callback reports accumulated text, so each update replaces the prior one.
 */
export function useChatStream({ onDone, onError }: UseChatStreamOptions = {}) {
  const [streamingText, setStreamingText] = useState<string | null>(null);
  const [pendingTurn, setPendingTurn] = useState<PendingTurn | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const send = useCallback(
    async (question: string, conversationId: string, docIds: string[] | null) => {
      const controller = new AbortController();
      abortRef.current = controller;
      const turn = { conversationId, question };
      setPendingTurn(turn);
      setStreamingText("");
      try {
        for await (const evt of streamChat(
          { question, conversation_id: conversationId, doc_ids: docIds },
          controller.signal
        )) {
          if (evt.event === "delta") {
            setStreamingText(evt.data.text);
          } else if (evt.event === "done") {
            setStreamingText(null);
            setPendingTurn(null);
            onDone?.(evt.data, turn);
          } else if (evt.event === "error") {
            setStreamingText(null);
            setPendingTurn(null);
            onError?.(evt.data.message, turn);
          }
        }
      } catch (err) {
        setStreamingText(null);
        if (!(err instanceof DOMException && err.name === "AbortError")) {
          onError?.(err instanceof Error ? err.message : "Something went wrong.", turn);
        }
      } finally {
        // A cancelled stream can finish after a newer one has started.
        if (abortRef.current === controller) {
          setPendingTurn(null);
          abortRef.current = null;
        }
      }
    },
    [onDone, onError]
  );

  const cancel = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  return { streamingText, pendingTurn, send, cancel };
}
