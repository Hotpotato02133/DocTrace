import { useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import type { VerifiedSource } from "../types/api";
import { sourceKey } from "../lib/citations";

interface SourcesDrawerProps {
  sources: VerifiedSource[];
  highlightedKey: string | null;
}

export default function SourcesDrawer({ sources, highlightedKey }: SourcesDrawerProps) {
  const [expanded, setExpanded] = useState(false);
  if (sources.length === 0) return null;

  return (
    <div className="mt-2 rounded-lg border border-border-light dark:border-border-dark">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between px-3 py-2 text-left text-sm font-medium
          text-slate-700 dark:text-slate-200"
      >
        <span>Verified Sources ({sources.length})</span>
        {expanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
      </button>
      {expanded && (
        <div className="space-y-2 border-t border-border-light px-3 py-2 dark:border-border-dark">
          {sources.map((src, idx) => {
            const key = sourceKey(src.filename, src.page_number);
            const isHighlighted = key === highlightedKey;
            return (
              <div
                key={src.chunk_id}
                id={`source-card-${key}`}
                className={`rounded-md border-l-[3px] border-verified bg-slate-50 p-3 text-sm
                  transition-colors dark:bg-slate-800/60 ${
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
                <p className="whitespace-pre-wrap text-slate-700 dark:text-slate-200">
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
