import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowUp, FileText, Loader2 } from "lucide-react";
import type { ChatMessage } from "../types/api";
import { AnswerMarkdown, sourceKey } from "../lib/citations";
import SourcesDrawer, { type CitationFocus } from "./SourcesDrawer";

const SUGGESTED_PROMPTS: { label: string; prompt: string }[] = [
  {
    label: "Summarize key findings",
    prompt: "Summarize the key findings across my uploaded documents.",
  },
  {
    label: "List metrics & dates",
    prompt: "List all important numbers, metrics, and dates mentioned.",
  },
  {
    label: "Compare sources",
    prompt: "Compare the main points and differences across my documents.",
  },
];

const COMPOSER_MAX_HEIGHT = 160;

interface ChatViewProps {
  conversationTitle: string;
  messages: ChatMessage[];
  /** Answer so far, or null when nothing is streaming into this conversation. */
  streamingText: string | null;
  /** True while any conversation is streaming; only one answer runs at a time. */
  isStreaming: boolean;
  hasDocuments: boolean;
  documentCount: number;
  totalPages: number;
  scopedCount: number | null;
  onSend: (question: string) => void;
  onLoadSample: () => Promise<void>;
}

export default function ChatView({
  conversationTitle,
  messages,
  streamingText,
  isStreaming,
  hasDocuments,
  documentCount,
  totalPages,
  scopedCount,
  onSend,
  onLoadSample,
}: ChatViewProps) {
  const [input, setInput] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, COMPOSER_MAX_HEIGHT)}px`;
  }, [input, hasDocuments]);

  const submit = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || isStreaming) return;
    onSend(trimmed);
    setInput("");
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit(input);
    }
  };

  const isEmpty = messages.length === 0 && streamingText === null;
  const canSend = hasDocuments && !isStreaming && input.trim().length > 0;

  const scopeLabel = !hasDocuments
    ? "No sources"
    : scopedCount !== null
      ? `${scopedCount} of ${documentCount} sources`
      : `${documentCount} source${documentCount === 1 ? "" : "s"} · ${totalPages}p`;

  const chatHeader = (
    <div className="hidden h-12 shrink-0 items-center justify-between border-b border-rule px-5 md:flex">
      <div className="flex min-w-0 items-center gap-2">
        <span className="truncate text-[13px] font-medium text-ink">
          {isEmpty ? "New chat" : conversationTitle}
        </span>
      </div>
      <div className="flex items-center gap-2 font-mono text-[11px] text-muted tabular-nums">
        <span
          aria-hidden="true"
          className={`h-1.5 w-1.5 rounded-full ${
            hasDocuments ? "bg-verified" : "bg-muted/60"
          }`}
        />
        <span>{scopeLabel}</span>
      </div>
    </div>
  );

  const composer = (
    <div
      className="mx-auto w-full max-w-3xl rounded-2xl border border-border bg-surface
        transition-colors focus-within:border-accent"
    >
      <div className="px-4 pt-3 pb-1.5">
        <textarea
          ref={textareaRef}
          rows={1}
          value={input}
          disabled={!hasDocuments}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          aria-label="Message DocTrace"
          placeholder={
            hasDocuments
              ? "Ask anything about your documents..."
              : "Upload a document in the sidebar to start chatting..."
          }
          style={{ maxHeight: COMPOSER_MAX_HEIGHT }}
          className="scroller w-full resize-none bg-transparent text-[14.5px] leading-relaxed
            text-ink outline-none placeholder:text-muted disabled:cursor-not-allowed"
        />
      </div>
      <div className="flex items-center justify-between px-3 pb-2.5 pt-1">
        <div className="flex items-center gap-2 px-1">
          <span className="inline-flex items-center gap-1.5 rounded-md bg-raised px-2 py-0.5
            font-mono text-[11px] text-muted tabular-nums">
            <span
              aria-hidden="true"
              className={`h-1.5 w-1.5 rounded-full ${
                hasDocuments ? "bg-verified" : "bg-muted/60"
              }`}
            />
            {scopeLabel}
          </span>
        </div>
        <button
          type="button"
          onClick={() => submit(input)}
          disabled={!canSend}
          aria-label="Send message"
          title="Send (Enter)"
          className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full transition-colors
            ${
              canSend
                ? "bg-ink text-surface hover:opacity-90"
                : "cursor-not-allowed bg-raised text-muted"
            }`}
        >
          <ArrowUp size={16} strokeWidth={2.25} />
        </button>
      </div>
    </div>
  );

  if (isEmpty) {
    return (
      <div className="flex h-full flex-col">
        {chatHeader}
        <div className="scroller flex flex-1 flex-col items-center overflow-y-auto px-4 py-8">
          {/* Auto margins, not justify-center: that would cut off the top on short screens. */}
          <div className="my-auto w-full max-w-2xl">
            <div className="mb-6 text-center">
              <h1 className="text-[26px] font-semibold tracking-tight text-ink sm:text-[28px]">
                {hasDocuments ? "What would you like to verify?" : "Ask your documents"}
              </h1>
              <p className="mt-1.5 text-[14px] text-muted">
                {hasDocuments
                  ? "Every answer is grounded in your indexed sources with inline page citations."
                  : "Upload .pdf, .docx, .txt, or .md files in the sidebar to start a conversation."}
              </p>
            </div>

            {composer}

            {!hasDocuments ? (
              <SampleDocumentAction onLoad={onLoadSample} />
            ) : (
              <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
                {SUGGESTED_PROMPTS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    onClick={() => submit(p.prompt)}
                    title={p.prompt}
                    className="rounded-full border border-border bg-surface px-3.5 py-1.5
                      text-[12.5px] font-medium text-muted transition-colors
                      hover:border-accent/60 hover:bg-raised hover:text-ink"
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      {chatHeader}
      <div className="scroller flex-1 overflow-y-auto px-4 py-6 sm:px-6">
        <div className="mx-auto max-w-3xl space-y-6">
          {messages.map((msg, idx) => (
            <MessageRow key={idx} message={msg} />
          ))}
          {streamingText !== null && (
            <div className="flex items-start gap-3.5">
              <AssistantBadge />
              <div className="min-w-0 flex-1 pt-0.5">
                {streamingText === "" ? (
                  <TypingIndicator />
                ) : (
                  <div className="text-[14.5px] leading-[1.65] text-ink">
                    <AnswerMarkdown text={`${streamingText} ▌`} />
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="pb-safe bg-ground px-4 pt-2 sm:px-6">
        {composer}
        <p className="mx-auto mt-2 max-w-3xl text-center text-[11px] text-muted">
          Answers come only from your indexed documents, and every citation is checked.
        </p>
      </div>
    </div>
  );
}

function AssistantBadge() {
  return (
    <div
      aria-hidden="true"
      className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg
        border border-border bg-surface font-mono text-[11px] font-semibold text-ink"
    >
      DT
    </div>
  );
}

function TypingIndicator() {
  return (
    <div className="flex items-center gap-2 py-1 text-[13px] text-muted">
      <span className="flex gap-1">
        <span className="typing-dot" />
        <span className="typing-dot" style={{ animationDelay: "0.15s" }} />
        <span className="typing-dot" style={{ animationDelay: "0.3s" }} />
      </span>
      Searching your sources...
    </div>
  );
}

function SampleDocumentAction({ onLoad }: { onLoad: () => Promise<void> }) {
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleClick = async () => {
    setError(null);
    setIsLoading(true);
    try {
      await onLoad();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the sample document.");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="mt-4 text-center">
      <button
        type="button"
        onClick={() => void handleClick()}
        disabled={isLoading}
        className="inline-flex items-center gap-2 rounded-full border border-border bg-surface
          px-4 py-1.5 text-[12.5px] font-medium text-muted transition-colors
          hover:border-accent/60 hover:bg-raised hover:text-ink disabled:cursor-progress
          disabled:opacity-60"
      >
        {isLoading ? (
          <Loader2 size={13} className="animate-spin text-accent" />
        ) : (
          <FileText size={13} />
        )}
        {isLoading ? "Indexing sample handbook..." : "No file handy? Load sample handbook"}
      </button>
      {error && <p className="mt-2 text-[12px] text-danger">{error}</p>}
    </div>
  );
}

function MessageRow({ message }: { message: ChatMessage }) {
  const [focus, setFocus] = useState<CitationFocus | null>(null);
  const verifiedKeys = useMemo(
    () => new Set((message.sources ?? []).map((s) => sourceKey(s.filename, s.page_number))),
    [message.sources]
  );

  if (message.role === "user") {
    return (
      <div className="ml-auto w-fit max-w-[88%] sm:max-w-[78%]">
        <div
          className="whitespace-pre-wrap rounded-2xl rounded-br-sm border border-border bg-raised
            px-4 py-2.5 text-[14.5px] leading-relaxed text-ink"
        >
          {message.content}
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-start gap-3.5">
      <AssistantBadge />
      <div className="min-w-0 flex-1 pt-0.5">
        <div className="text-[14.5px] leading-[1.65] text-ink">
          <AnswerMarkdown
            text={message.content}
            verifiedKeys={verifiedKeys}
            highlightedKey={focus?.key}
            onCiteClick={(key) => setFocus({ key })}
          />
        </div>
        <SourcesDrawer sources={message.sources ?? []} focus={focus} />
      </div>
    </div>
  );
}
