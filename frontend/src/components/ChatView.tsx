import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowUp, FileText, Loader2 } from "lucide-react";
import type { ChatMessage } from "../types/api";
import { AnswerMarkdown, sourceKey } from "../lib/citations";
import SourcesDrawer, { type CitationFocus } from "./SourcesDrawer";

const SUGGESTED_PROMPTS: { label: string; desc: string; prompt: string }[] = [
  {
    label: "Summarize key findings",
    desc: "Extract main conclusions with page citations.",
    prompt: "Summarize the key findings across my uploaded documents.",
  },
  {
    label: "Extract metrics & dates",
    desc: "Tabulate figures, deadlines, and thresholds.",
    prompt: "List all important numbers, metrics, and dates mentioned.",
  },
  {
    label: "Compare across sources",
    desc: "Identify agreements and contradictions.",
    prompt: "Compare the main points and differences across my documents.",
  },
];

const PIPELINE_SPECS = [
  {
    index: "01",
    title: "Ingest & chunk",
    detail: "Upload .pdf, .docx, .txt, or .md files in the sidebar to build a local corpus.",
  },
  {
    index: "02",
    title: "Hybrid retrieval & rerank",
    detail: "Queries run across dense embeddings and BM25 keywords, then pass through ONNX reranking.",
  },
  {
    index: "03",
    title: "Citation verification",
    detail: "Every claim is checked against retrieved passages and linked to its exact source and page.",
  },
];

const COMPOSER_MAX_HEIGHT = 160;

interface ChatViewProps {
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
    ? "No sources indexed"
    : scopedCount !== null
      ? `Scope: ${scopedCount} of ${documentCount} sources`
      : `Scope: All ${documentCount} source${documentCount === 1 ? "" : "s"} (${totalPages}p)`;

  const composer = (
    <div
      className="mx-auto w-full max-w-3xl rounded-md border border-border bg-surface
        transition-colors focus-within:border-accent"
    >
      <div className="flex items-end gap-2 px-3.5 pt-2.5 pb-2">
        <textarea
          ref={textareaRef}
          rows={1}
          value={input}
          disabled={!hasDocuments}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          aria-label="Ask a question about your documents"
          placeholder={
            hasDocuments
              ? "Ask a question grounded in your sources..."
              : "Upload or load a sample document to begin querying..."
          }
          style={{ maxHeight: COMPOSER_MAX_HEIGHT }}
          className="scroller flex-1 resize-none bg-transparent py-1 text-[14px] leading-relaxed
            text-ink outline-none placeholder:text-muted disabled:cursor-not-allowed"
        />
        <button
          type="button"
          onClick={() => submit(input)}
          disabled={!canSend}
          aria-label="Send question"
          title="Send (Enter)"
          className={`flex h-8 w-8 shrink-0 items-center justify-center rounded transition-colors
            ${
              canSend
                ? "bg-accent text-white hover:bg-accent-hover"
                : "cursor-not-allowed bg-raised text-muted"
            }`}
        >
          <ArrowUp size={16} strokeWidth={2} />
        </button>
      </div>
      <div className="flex items-center justify-between border-t border-rule px-3.5 py-1.5">
        <span className="font-mono text-[11px] text-muted tabular-nums">{scopeLabel}</span>
        <span className="hidden font-mono text-[11px] text-muted sm:inline">
          Enter to send · Shift+Enter for newline
        </span>
      </div>
    </div>
  );

  if (isEmpty) {
    return (
      <div className="scroller flex h-full flex-col overflow-y-auto px-4 py-8 sm:px-8">
        <div className="mx-auto my-auto w-full max-w-3xl">
          {/* Workspace status strip */}
          <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-muted tabular-nums">
            <span className="inline-flex items-center gap-1.5 text-ink">
              <span
                aria-hidden="true"
                className={`h-1.5 w-1.5 rounded-full ${
                  hasDocuments ? "bg-verified" : "bg-muted"
                }`}
              />
              {hasDocuments ? "Corpus ready" : "Awaiting sources"}
            </span>
            <span>·</span>
            <span>Hybrid BM25 + Dense + ONNX</span>
            <span>·</span>
            <span>Strict citation verification</span>
          </div>

          <h1 className="text-[26px] font-semibold leading-tight tracking-tight text-ink">
            {hasDocuments ? "Query your indexed sources" : "Answers you can verify"}
          </h1>
          <p className="mt-1.5 max-w-2xl text-[14px] leading-relaxed text-muted">
            {hasDocuments
              ? "Ask a specific question below. Every factual claim is checked against retrieved passages and linked to its page."
              : "Upload documents in the sidebar to ask questions with verifiable, passage-level inline citations."}
          </p>

          <div className="mt-6">{composer}</div>

          {!hasDocuments ? (
            <div className="mt-6 space-y-6">
              <SampleDocumentBar onLoad={onLoadSample} />

              <div className="rounded-md border border-border bg-surface">
                <div className="border-b border-border px-4 py-2.5">
                  <span className="text-[12px] font-medium text-muted">
                    Verification pipeline
                  </span>
                </div>
                <div className="divide-y divide-rule">
                  {PIPELINE_SPECS.map((step) => (
                    <div
                      key={step.index}
                      className="flex items-baseline gap-4 px-4 py-3 text-[13px]"
                    >
                      <span className="font-mono text-[11px] font-medium text-accent tabular-nums">
                        {step.index}
                      </span>
                      <div className="min-w-0 flex-1 sm:flex sm:items-baseline sm:gap-4">
                        <span className="block shrink-0 font-medium text-ink sm:w-44">
                          {step.title}
                        </span>
                        <span className="mt-0.5 block text-muted sm:mt-0">
                          {step.detail}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className="mt-6">
              <div className="mb-2.5 text-[12px] font-medium text-muted">
                Suggested queries
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                {SUGGESTED_PROMPTS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    onClick={() => submit(p.prompt)}
                    title={p.prompt}
                    className="rounded-md border border-border bg-surface p-3.5 text-left
                      transition-colors hover:border-accent/60 hover:bg-raised/40"
                  >
                    <div className="text-[13px] font-medium text-ink">{p.label}</div>
                    <div className="mt-1 text-[12px] leading-snug text-muted">{p.desc}</div>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="scroller flex-1 overflow-y-auto px-4 py-6 sm:px-6">
        <div className="mx-auto max-w-3xl space-y-5">
          {messages.map((msg, idx) => (
            <MessageRow key={idx} message={msg} />
          ))}
          {streamingText !== null && (
            <div className="rounded-md border border-border bg-surface px-5 py-4">
              <div className="mb-2.5 flex items-center justify-between border-b border-rule pb-2">
                <span className="text-[12px] font-semibold text-ink">DocTrace</span>
                <span className="font-mono text-[11px] text-accent">Streaming</span>
              </div>
              {streamingText === "" ? (
                <TypingIndicator />
              ) : (
                <div className="text-[14px] leading-[1.65] text-ink">
                  <AnswerMarkdown text={`${streamingText} ▌`} />
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="pb-safe border-t border-border bg-ground px-4 pt-3 sm:px-6">
        {composer}
        <p className="mx-auto mt-2 max-w-3xl text-center text-[11px] text-muted">
          Answers are restricted to your indexed sources, and every citation is verified.
        </p>
      </div>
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
      Searching indexed passages...
    </div>
  );
}

function SampleDocumentBar({ onLoad }: { onLoad: () => Promise<void> }) {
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
    <div>
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-surface px-4 py-3">
        <div className="flex items-center gap-2.5 text-[13px]">
          <FileText size={15} className="shrink-0 text-muted" />
          <span className="text-muted">
            No file handy? Index the included sample handbook to test citations.
          </span>
        </div>
        <button
          type="button"
          onClick={() => void handleClick()}
          disabled={isLoading}
          className="inline-flex items-center gap-1.5 rounded border border-border bg-raised
            px-3 py-1.5 text-[12px] font-medium text-ink transition-colors hover:border-accent/60
            disabled:cursor-progress disabled:opacity-60"
        >
          {isLoading && <Loader2 size={13} className="animate-spin text-accent" />}
          {isLoading ? "Indexing..." : "Load sample handbook"}
        </button>
      </div>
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
      <div className="ml-auto w-fit max-w-[90%] sm:max-w-[80%]">
        <div
          className="whitespace-pre-wrap rounded-md border border-border bg-raised px-4 py-2.5
            text-[14px] leading-relaxed text-ink"
        >
          {message.content}
        </div>
      </div>
    );
  }

  const sourceCount = message.sources?.length ?? 0;

  return (
    <div className="rounded-md border border-border bg-surface px-5 py-4">
      <div className="mb-2.5 flex items-center justify-between border-b border-rule pb-2">
        <span className="text-[12px] font-semibold text-ink">DocTrace</span>
        {sourceCount > 0 && (
          <span className="font-mono text-[11px] text-verified tabular-nums">
            {sourceCount} verified source{sourceCount === 1 ? "" : "s"}
          </span>
        )}
      </div>
      <div className="text-[14px] leading-[1.65] text-ink">
        <AnswerMarkdown
          text={message.content}
          verifiedKeys={verifiedKeys}
          highlightedKey={focus?.key}
          onCiteClick={(key) => setFocus({ key })}
        />
      </div>
      <SourcesDrawer sources={message.sources ?? []} focus={focus} />
    </div>
  );
}
