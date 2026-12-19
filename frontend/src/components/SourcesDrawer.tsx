import { useEffect, useRef, useState } from "react";
import { ChevronDown, ShieldCheck } from "lucide-react";
import type { VerifiedSource } from "../types/api";
import { sourceKey } from "../lib/citations";

/** The citation last clicked. A new object per click, so re-clicking scrolls again. */
export interface CitationFocus {
  key: string;
}

interface SourcesDrawerProps {
  sources: VerifiedSource[];
  focus: CitationFocus | null;
}

export default function SourcesDrawer({ sources, focus }: SourcesDrawerProps) {
  const [expanded, setExpanded] = useState(false);
  const focusedCardRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (focus) setExpanded(true);
  }, [focus]);

  // Separate from the effect above: the card only exists once the drawer has expanded.
  useEffect(() => {
    if (focus && expanded) {
      focusedCardRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [focus, expanded]);

  // Several passages can share a page; scroll to the first.
  const focusedIndex = sources.findIndex(
    (src) => sourceKey(src.filename, src.page_number) === focus?.key
  );

  if (sources.length === 0) return null;

  return (
    <div className="mt-3 overflow-hidden rounded-xl border border-verified/25 bg-verified/[0.04]
      dark:border-verified/20 dark:bg-verified/[0.06]">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm font-medium
          text-slate-700 transition-colors hover:bg-verified/[0.06] dark:text-ink-dark"
      >
        <ShieldCheck size={16} className="text-verified" />
        <span>Verified Sources ({sources.length})</span>
        <ChevronDown
          size={16}
          className={`ml-auto transition-transform duration-200 ${expanded ? "rotate-180" : ""}`}
        />
      </button>
      {expanded && (
        <div className="space-y-2 border-t border-verified/20 px-3 py-3">
          {sources.map((src, idx) => {
            const key = sourceKey(src.filename, src.page_number);
            const isHighlighted = key === focus?.key;
            return (
              <div
                key={src.chunk_id}
                ref={idx === focusedIndex ? focusedCardRef : undefined}
                className={`message-in rounded-lg border-l-[3px] border-verified bg-white/80 p-3
                  text-sm shadow-sm transition-shadow dark:bg-elevated-dark/80 ${
                    isHighlighted ? "ring-2 ring-verified/60" : ""
                  }`}
              >
                <div className="mb-1 flex items-center gap-2 text-xs">
                  <span className="citation-pill">
                    #{idx + 1} · {src.filename}, p. {src.page_number}
                  </span>
                  {src.score !== null && (
                    <span className="text-muted-light dark:text-muted-dark">
                      relevance {src.score.toFixed(2)}
                    </span>
                  )}
                </div>
                <p className="whitespace-pre-wrap text-slate-700 dark:text-ink-dark">
                  {src.snippet}
                </p>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
