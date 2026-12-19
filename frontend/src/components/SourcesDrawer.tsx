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
    <div className="mt-4 rounded border border-border bg-ground/60">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-[12px] font-medium
          text-ink transition-colors hover:bg-raised/60"
      >
        <ShieldCheck size={14} className="shrink-0 text-verified" />
        <span>Verified passages</span>
        <span className="font-mono text-[11px] text-muted tabular-nums">({sources.length})</span>
        <ChevronDown
          size={14}
          className={`ml-auto text-muted transition-transform duration-150 ${
            expanded ? "rotate-180" : ""
          }`}
        />
      </button>

      {expanded && (
        <div className="divide-y divide-rule border-t border-border">
          {sources.map((src, idx) => {
            const key = sourceKey(src.filename, src.page_number);
            const isHighlighted = key === focus?.key;
            return (
              <div
                key={src.chunk_id}
                ref={idx === focusedIndex ? focusedCardRef : undefined}
                className={`border-l-2 px-3.5 py-3 text-[13px] transition-colors ${
                  isHighlighted
                    ? "border-verified bg-verified/[0.06]"
                    : "border-verified/40 bg-surface"
                }`}
              >
                <div className="mb-1.5 flex items-center justify-between gap-2">
                  <span className="font-mono text-[11px] font-medium text-verified tabular-nums">
                    #{idx + 1} · {src.filename} · p. {src.page_number}
                  </span>
                  {src.score !== null && (
                    <span className="font-mono text-[11px] text-muted tabular-nums">
                      score {src.score.toFixed(2)}
                    </span>
                  )}
                </div>
                <p className="whitespace-pre-wrap leading-relaxed text-ink/90">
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
