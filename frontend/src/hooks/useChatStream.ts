import { useCallback, useRef, useState } from "react";
import { streamChat } from "../lib/api";
import type { ChatDoneEvent } from "../types/api";

interface UseChatStreamOptions {
  onDone?: (result: ChatDoneEvent) => void;
  onError?: (message: string) => void;
}

/**
 * Drives POST /api/chat/stream. `streamingText` is the full answer-so-far on
 * every `delta` event (not a token to append) — the backend's on_delta
 * callback reports accumulated text, so each update replaces the prior one.
 */
export function useChatStream({ onDone, onError }: UseChatStreamOptions = {}) {
  const [streamingText, setStreamingText] = useState<string | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const send = useCallback(
    async (question: string, conversationId: string, docIds: string[] | null) => {
      const controller = new AbortController();
      abortRef.current = controller;
      setIsStreaming(true);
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
            onDone?.(evt.data);
          } else if (evt.event === "error") {
            setStreamingText(null);
            onError?.(evt.data.message);
          }
        }
      } catch (err) {
        setStreamingText(null);
        if (!(err instanceof DOMException && err.name === "AbortError")) {
          onError?.(err instanceof Error ? err.message : "Something went wrong.");
        }
      } finally {
        setIsStreaming(false);
        abortRef.current = null;
      }
    },
    [onDone, onError]
  );

  const cancel = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  return { streamingText, isStreaming, send, cancel };
}
