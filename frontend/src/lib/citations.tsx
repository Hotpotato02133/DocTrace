import type { ReactNode } from "react";

// Mirrors app/generation/citation_parser.py's CITATION_PATTERN.
const CITATION_PATTERN = /\[\s*Source\s*:\s*([^,[\]]+?)\s*,\s*(?:p\.?|page)\s*(\d+)\s*\]/gi;

export function sourceKey(filename: string, page: number): string {
  return `${filename.trim().toLowerCase()}::${page}`;
}

/**
 * Splits `text` on `[Source: filename, p. X]` tags, rendering each as a
 * clickable Emerald pill that reports its `sourceKey` to `onCiteClick`.
 */
export function renderWithCitations(
  text: string,
  onCiteClick: (key: string) => void,
  highlightedKey: string | null
): ReactNode[] {
  const nodes: ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let keyCounter = 0;

  CITATION_PATTERN.lastIndex = 0;
  while ((match = CITATION_PATTERN.exec(text)) !== null) {
    const [full, filename, pageStr] = match;
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const page = Number(pageStr);
    const key = sourceKey(filename, page);
    nodes.push(
      <span
        key={`cite-${keyCounter++}`}
        className={`citation-pill ${highlightedKey === key ? "is-highlighted" : ""}`}
        onClick={() => onCiteClick(key)}
        title={`${filename.trim()}, p. ${page}`}
      >
        Source: {filename.trim()}, p. {page}
      </span>
    );
    lastIndex = match.index + full.length;
  }
  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}
