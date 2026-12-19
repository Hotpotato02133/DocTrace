import { lazy, Suspense, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ArrowUp,
  CalendarClock,
  FileText,
  GitCompareArrows,
  Layers,
  ListChecks,
  ShieldCheck,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import type { ChatMessage } from "../types/api";
import { AnswerMarkdown, sourceKey } from "../lib/citations";
import SourcesDrawer, { type CitationFocus } from "./SourcesDrawer";

// Code-split: three.js + react-three-fiber are sizeable and purely
// decorative, so they must never block the initial chat UI from loading.
const GeminiOrb = lazy(() => import("./GeminiOrb"));

const SUGGESTED_PROMPTS: { label: string; prompt: string; icon: ReactNode }[] = [
  {
    label: "Summarize key findings",
    prompt: "Summarize the key findings across my uploaded documents.",
    icon: <ListChecks size={16} />,
  },
  {
    label: "Key metrics & dates",
    prompt: "List all important numbers, metrics, and dates mentioned.",
    icon: <CalendarClock size={16} />,
  },
  {
    label: "Compare sources",
    prompt: "Compare the main points and differences across my documents.",
    icon: <GitCompareArrows size={16} />,
  },
];

const STEPS = [
  {
    title: "Upload sources",
    desc: "Drop .pdf, .docx, .txt, or .md files in the sidebar.",
    icon: <UploadCloud size={18} />,
  },
  {
    title: "Hybrid indexing",
    desc: "Dense vectors, BM25 keywords, and ONNX reranking.",
    icon: <Layers size={18} />,
  },
  {
    title: "Ask & verify",
    desc: "Every claim links to the exact passage it came from.",
    icon: <ShieldCheck size={18} />,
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
  onSend: (question: string) => void;
  onLoadSample: () => Promise<void>;
}

export default function ChatView({
  messages,
  streamingText,
  isStreaming,
  hasDocuments,
  onSend,
  onLoadSample,
}: ChatViewProps) {
  const [input, setInput] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // Grow the textarea with its content, up to a cap, then scroll inside it.
  // The placeholder changes with hasDocuments and can wrap, so re-measure then too.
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

  // Shared by both placements below: centered on the welcome screen, pinned
  // to the bottom once a conversation is underway.
  const inputBar = (
    <div className="composer-ring mx-auto max-w-3xl">
      <div
        className="flex items-end gap-2 rounded-[calc(1.75rem-1.5px)] bg-white/90 py-2 pl-4 pr-2
          backdrop-blur-xl dark:bg-card-dark/90"
      >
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
              ? "Ask DocTrace about your documents..."
              : "Upload and index at least one document in the sidebar first..."
          }
          style={{ maxHeight: COMPOSER_MAX_HEIGHT }}
          className="scrollbar-thin flex-1 resize-none bg-transparent py-2 text-[0.95rem] outline-none
            placeholder:text-muted-light disabled:cursor-not-allowed dark:placeholder:text-muted-dark"
        />
        <button
          type="button"
          onClick={() => submit(input)}
          disabled={!canSend}
          aria-label="Send question"
          title="Send (Enter)"
          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full
            text-white transition-all duration-200
            ${
              canSend
                ? "send-button hover:scale-105 hover:brightness-110 active:scale-90"
                : "cursor-not-allowed bg-slate-300 dark:bg-elevated-dark dark:text-muted-dark"
            }`}
        >
          <ArrowUp size={18} strokeWidth={2.5} />
        </button>
      </div>
    </div>
  );

  if (isEmpty) {
    return (
      <div className="scrollbar-thin flex h-full flex-col items-center justify-center
        overflow-y-auto px-3 py-8 sm:px-4">
        <div className="w-full max-w-3xl">
          <EmptyStateHeader hasDocuments={hasDocuments} />
          <div className="fade-up mt-8" style={{ animationDelay: "240ms" }}>
            {inputBar}
          </div>
          {!hasDocuments && <SampleDocumentButton onLoad={onLoadSample} />}
          <EmptyStateSuggestions hasDocuments={hasDocuments} onPick={submit} />
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="scrollbar-thin flex-1 overflow-y-auto px-3 py-4 sm:px-4 sm:py-8">
        <div className="mx-auto max-w-3xl space-y-6">
          {messages.map((msg, idx) => (
            <MessageBubble key={idx} message={msg} />
          ))}
          {streamingText !== null && (
            <div className="message-in flex items-start gap-3">
              <AssistantAvatar active />
              <div className="glass min-w-0 flex-1 rounded-2xl rounded-tl-md px-4 py-3">
                {streamingText === "" ? (
                  <TypingIndicator />
                ) : (
                  <div className="text-[0.98rem] leading-relaxed">
                    <AnswerMarkdown text={`${streamingText} ▌`} />
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="pb-safe bg-gradient-to-t from-surface-light via-surface-light/85 to-transparent
        px-3 pt-4 sm:px-4 dark:from-surface-dark dark:via-surface-dark/85">
        {inputBar}
        <p className="mx-auto mt-2 max-w-3xl text-center text-[0.7rem] text-muted-light
          dark:text-muted-dark">
          Answers come only from your documents, and every citation is checked.
          <span className="hidden sm:inline"> Shift + Enter for a new line.</span>
        </p>
      </div>
    </div>
  );
}

function AssistantAvatar({ active = false }: { active?: boolean }) {
  return (
    <div
      className={`send-button mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl
        text-white ${active ? "animate-pulse" : ""}`}
    >
      <Sparkles size={16} />
    </div>
  );
}

function TypingIndicator() {
  return (
    <div className="flex items-center gap-2 py-1 text-sm text-muted-light dark:text-muted-dark">
      <span className="flex gap-1">
        <span className="typing-dot" />
        <span className="typing-dot" style={{ animationDelay: "0.15s" }} />
        <span className="typing-dot" style={{ animationDelay: "0.3s" }} />
      </span>
      Searching your sources...
    </div>
  );
}

function EmptyStateHeader({ hasDocuments }: { hasDocuments: boolean }) {
  return (
    <div className="text-center">
      <div className="fade-up relative mx-auto mb-6 h-24 w-24">
        <div className="orb-halo" />
        <Suspense
          fallback={
            <div className="relative h-24 w-24 rounded-full bg-gradient-to-br from-accent to-verified" />
          }
        >
          <GeminiOrb size={96} className="relative" />
        </Suspense>
      </div>

      <div
        className="fade-up glass mx-auto mb-4 inline-flex items-center gap-2 rounded-full px-3 py-1
          text-xs font-medium text-slate-600 dark:text-ink-dark"
        style={{ animationDelay: "60ms" }}
      >
        <span className="live-dot h-2 w-2 rounded-full bg-verified" />
        Hybrid search · ONNX reranking · Verified citations
      </div>

      <h1
        className="fade-up text-shimmer text-4xl font-extrabold tracking-tight sm:text-5xl"
        style={{ animationDelay: "120ms" }}
      >
        {hasDocuments ? "Hello, Researcher" : "Meet DocTrace"}
      </h1>
      <p
        className="fade-up mx-auto mt-3 max-w-lg text-[1.02rem] text-muted-light dark:text-muted-dark"
        style={{ animationDelay: "180ms" }}
      >
        {hasDocuments
          ? "What would you like to verify in your documents today?"
          : "Ask complex questions across your documents. Every claim is grounded in your sources with verifiable inline citations."}
      </p>
    </div>
  );
}

function SampleDocumentButton({ onLoad }: { onLoad: () => Promise<void> }) {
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
    <div className="fade-up mt-5 text-center" style={{ animationDelay: "300ms" }}>
      <button
        type="button"
        onClick={() => void handleClick()}
        disabled={isLoading}
        className="glass group inline-flex items-center gap-2 rounded-full px-4 py-2 text-sm
          font-medium text-accent transition-all hover:-translate-y-0.5 hover:border-accent/50
          hover:shadow-[0_10px_30px_-12px_rgb(99_102_241/0.6)] disabled:cursor-progress
          disabled:opacity-70 dark:text-indigo-300"
      >
        <FileText size={15} className={isLoading ? "animate-pulse" : "transition-transform group-hover:rotate-[-8deg]"} />
        {isLoading ? "Indexing the sample document..." : "No file handy? Load a sample document"}
      </button>
      {error && <p className="mt-2 text-sm text-red-500">{error}</p>}
    </div>
  );
}

function EmptyStateSuggestions({
  hasDocuments,
  onPick,
}: {
  hasDocuments: boolean;
  onPick: (prompt: string) => void;
}) {
  if (hasDocuments) {
    return (
      <div className="mt-6 grid gap-3 sm:grid-cols-3">
        {SUGGESTED_PROMPTS.map((p, idx) => (
          <button
            key={p.label}
            type="button"
            onClick={() => onPick(p.prompt)}
            title={p.prompt}
            className="fade-up glass group flex items-center gap-2.5 rounded-2xl px-3.5 py-3 text-left
              text-sm font-medium text-slate-700 transition-all duration-200 hover:-translate-y-1
              hover:border-accent/50 hover:shadow-[0_14px_34px_-14px_rgb(99_102_241/0.55)]
              dark:text-ink-dark"
            style={{ animationDelay: `${320 + idx * 80}ms` }}
          >
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl
              bg-accent/10 text-accent transition-colors group-hover:bg-accent group-hover:text-white
              dark:text-indigo-300">
              {p.icon}
            </span>
            {p.label}
          </button>
        ))}
      </div>
    );
  }

  return (
    <div className="mt-8 grid gap-3 sm:grid-cols-3">
      {STEPS.map((s, idx) => (
        <div
          key={s.title}
          className="fade-up glass group relative overflow-hidden rounded-2xl p-4 text-left
            transition-all duration-300 hover:-translate-y-1 hover:border-accent/40
            hover:shadow-[0_18px_40px_-18px_rgb(99_102_241/0.55)]"
          style={{ animationDelay: `${380 + idx * 90}ms` }}
        >
          <div className="pointer-events-none absolute -right-8 -top-8 h-24 w-24 rounded-full
            bg-accent/10 blur-2xl transition-opacity duration-300 group-hover:bg-verified/20" />
          <div className="flex items-center justify-between">
            <span className="send-button flex h-9 w-9 items-center justify-center rounded-xl text-white">
              {s.icon}
            </span>
            <span className="text-xs font-bold uppercase tracking-widest text-muted-light/70
              dark:text-muted-dark/70">
              Step {idx + 1}
            </span>
          </div>
          <div className="mt-3 text-sm font-semibold">{s.title}</div>
          <div className="mt-1 text-sm text-muted-light dark:text-muted-dark">{s.desc}</div>
        </div>
      ))}
    </div>
  );
}

function MessageBubble({ message }: { message: ChatMessage }) {
  // Per message, so a citation only ever opens the sources of its own answer.
  const [focus, setFocus] = useState<CitationFocus | null>(null);
  const verifiedKeys = useMemo(
    () => new Set((message.sources ?? []).map((s) => sourceKey(s.filename, s.page_number))),
    [message.sources]
  );

  if (message.role === "user") {
    return (
      <div
        className="message-in ml-auto w-fit max-w-[90%] whitespace-pre-wrap rounded-2xl rounded-br-md
          bg-gradient-to-br from-indigo-600 to-violet-600 px-4 py-3 text-[0.98rem] text-white
          shadow-[0_10px_28px_-12px_rgb(79_70_229/0.7)] sm:max-w-[80%]"
      >
        {message.content}
      </div>
    );
  }

  return (
    <div className="message-in flex items-start gap-3">
      <AssistantAvatar />
      <div className="glass min-w-0 flex-1 rounded-2xl rounded-tl-md px-4 py-3">
        <div className="text-[0.98rem] leading-relaxed">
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
