import { useRef, useState } from "react";
import { Sparkles, Send } from "lucide-react";
import type { ChatMessage } from "../types/api";
import { renderWithCitations } from "../lib/citations";
import SourcesDrawer from "./SourcesDrawer";

const SUGGESTED_PROMPTS: { label: string; prompt: string }[] = [
  { label: "✦ Summarize key findings", prompt: "Summarize the key findings across my uploaded documents." },
  { label: "✦ Key metrics & dates", prompt: "List all important numbers, metrics, and dates mentioned." },
  { label: "✦ Compare sources", prompt: "Compare the main points and differences across my documents." },
];

interface ChatViewProps {
  messages: ChatMessage[];
  streamingText: string | null;
  isStreaming: boolean;
  hasDocuments: boolean;
  highlightedKey: string | null;
  onSend: (question: string) => void;
  onCiteClick: (key: string) => void;
}

export default function ChatView({
  messages,
  streamingText,
  isStreaming,
  hasDocuments,
  highlightedKey,
  onSend,
  onCiteClick,
}: ChatViewProps) {
  const [input, setInput] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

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

  const isEmpty = messages.length === 0 && !streamingText;

  return (
    <div className="flex h-full flex-col">
      <div className="scrollbar-thin flex-1 overflow-y-auto px-3 py-4 sm:px-4 sm:py-6">
        <div className="mx-auto max-w-3xl">
          {isEmpty ? (
            <EmptyState hasDocuments={hasDocuments} onPick={submit} />
          ) : (
            <div className="space-y-5">
              {messages.map((msg, idx) => (
                <MessageBubble
                  key={idx}
                  message={msg}
                  highlightedKey={highlightedKey}
                  onCiteClick={onCiteClick}
                />
              ))}
              {streamingText !== null && (
                <div className="message-in rounded-2xl px-1 py-2 text-[0.98rem] leading-relaxed">
                  {renderWithCitations(`${streamingText} ▌`, onCiteClick, highlightedKey)}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="pb-safe border-t border-border-light bg-gradient-to-t from-surface-light
        to-transparent px-3 pt-2 sm:px-4 dark:border-border-dark dark:from-surface-dark">
        <div className="mx-auto flex max-w-3xl items-end gap-2 rounded-[1.75rem] border
          border-border-light bg-white px-3 py-2 shadow-sm dark:border-border-dark dark:bg-card-dark">
          <textarea
            ref={textareaRef}
            rows={1}
            value={input}
            disabled={!hasDocuments}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={
              hasDocuments
                ? "Ask DocTrace about your documents..."
                : "Upload and index at least one document in the sidebar first..."
            }
            className="max-h-40 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm outline-none
              placeholder:text-muted-light disabled:cursor-not-allowed dark:placeholder:text-muted-dark"
          />
          <button
            type="button"
            onClick={() => submit(input)}
            disabled={!hasDocuments || isStreaming || !input.trim()}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-accent
              text-white transition-all hover:bg-accent-hover active:scale-90
              disabled:cursor-not-allowed disabled:bg-slate-300 disabled:active:scale-100
              dark:disabled:bg-slate-700"
          >
            <Send size={16} />
          </button>
        </div>
      </div>
    </div>
  );
}

function EmptyState({
  hasDocuments,
  onPick,
}: {
  hasDocuments: boolean;
  onPick: (prompt: string) => void;
}) {
  if (hasDocuments) {
    return (
      <div className="pt-10 text-center sm:pt-16">
        <h1 className="bg-gradient-to-br from-accent to-verified bg-clip-text text-3xl font-bold
          text-transparent sm:text-4xl">
          Hello, Researcher
        </h1>
        <p className="mx-auto mt-2 max-w-md text-muted-light dark:text-muted-dark">
          What would you like to verify in your documents today?
        </p>
        <div className="mt-6 grid gap-3 sm:grid-cols-3">
          {SUGGESTED_PROMPTS.map((p) => (
            <button
              key={p.label}
              onClick={() => onPick(p.prompt)}
              title={p.prompt}
              className="rounded-xl border border-border-light px-3 py-2 text-sm text-slate-700
                transition-colors hover:border-accent dark:border-border-dark
                dark:text-slate-200"
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="pt-10 text-center sm:pt-16">
      <h1 className="bg-gradient-to-br from-accent to-verified bg-clip-text text-3xl font-bold
        text-transparent sm:text-4xl">
        Meet DocTrace
      </h1>
      <p className="mx-auto mt-2 max-w-lg text-muted-light dark:text-muted-dark">
        Ask complex questions across your documents. Every claim is grounded in your sources with
        verifiable inline citations.
      </p>
      <div className="mt-6 grid gap-3 sm:grid-cols-3">
        {[
          { step: "Step 1", title: "Upload Sources", desc: "Drop .pdf, .docx, .txt, or .md files in the sidebar." },
          { step: "Step 2", title: "Hybrid Indexing", desc: "Dense vectors, BM25 keywords, and ONNX reranking." },
          { step: "Step 3", title: "Ask & Verify", desc: "Inspect inline citation pills and verbatim snippets." },
        ].map((s) => (
          <div
            key={s.step}
            className="rounded-xl border border-border-light p-4 text-left dark:border-border-dark"
          >
            <div className="text-xs font-bold uppercase tracking-wide text-accent">{s.step}</div>
            <div className="mt-1 text-sm font-semibold">{s.title}</div>
            <div className="mt-1 text-sm text-muted-light dark:text-muted-dark">{s.desc}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function MessageBubble({
  message,
  highlightedKey,
  onCiteClick,
}: {
  message: ChatMessage;
  highlightedKey: string | null;
  onCiteClick: (key: string) => void;
}) {
  if (message.role === "user") {
    return (
      <div className="message-in ml-auto max-w-[90%] rounded-[1.35rem] bg-slate-100 px-4 py-3
        text-[0.98rem] sm:max-w-[85%] dark:bg-slate-800">
        {message.content}
      </div>
    );
  }

  return (
    <div className="message-in flex items-start gap-2">
      <Sparkles size={18} className="mt-1 shrink-0 text-accent" />
      <div className="min-w-0 flex-1">
        <div className="text-[0.98rem] leading-relaxed">
          {renderWithCitations(message.content, onCiteClick, highlightedKey)}
        </div>
        <SourcesDrawer sources={message.sources ?? []} highlightedKey={highlightedKey} />
      </div>
    </div>
  );
}
