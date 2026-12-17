import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

// Mirrors app/generation/citation_parser.py's CITATION_PATTERN.
const CITATION_PATTERN = /\[\s*Source\s*:\s*([^,[\]]+?)\s*,\s*(?:p\.?|page)\s*(\d+)\s*\]/gi;
const CITATION_HREF = /^#cite-(\d+)-(.+)$/;

export function sourceKey(filename: string, page: number): string {
  return `${filename.trim().toLowerCase()}::${page}`;
}

/** Rewrites citation tags as Markdown links so they survive Markdown parsing. */
function citationsToLinks(text: string): string {
  return text.replace(CITATION_PATTERN, (_tag, filename: string, page: string) => {
    // encodeURIComponent leaves parentheses alone, but they would end the link early.
    const encoded = encodeURIComponent(filename).replace(/\(/g, "%28").replace(/\)/g, "%29");
    return `[source](#cite-${page}-${encoded})`;
  });
}

function parseCitationHref(href: string | undefined): { filename: string; page: number } | null {
  const match = href?.match(CITATION_HREF);
  if (!match) return null;
  try {
    return { page: Number(match[1]), filename: decodeURIComponent(match[2]) };
  } catch {
    return null;
  }
}

interface AnswerMarkdownProps {
  text: string;
  /** Keys of sources the backend verified. Citations outside this set (including every
   *  citation while an answer is still streaming) render as neutral, unclickable pills. */
  verifiedKeys?: Set<string>;
  highlightedKey?: string | null;
  onCiteClick?: (key: string) => void;
}

export function AnswerMarkdown({
  text,
  verifiedKeys,
  highlightedKey = null,
  onCiteClick,
}: AnswerMarkdownProps) {
  return (
    <div className="answer-markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        // Loading an image sends a request to whatever host the answer names, so a
        // malicious document could use one to leak conversation contents.
        disallowedElements={["img"]}
        components={{
          a: ({ href, children }) => {
            const citation = parseCitationHref(href);
            if (!citation) {
              return (
                <a href={href} target="_blank" rel="noopener noreferrer">
                  {children}
                </a>
              );
            }
            const key = sourceKey(citation.filename, citation.page);
            const label = `Source: ${citation.filename}, p. ${citation.page}`;
            if (!verifiedKeys?.has(key)) {
              return <span className="citation-pill is-pending">{label}</span>;
            }
            return (
              <button
                type="button"
                className={`citation-pill ${highlightedKey === key ? "is-highlighted" : ""}`}
                onClick={() => onCiteClick?.(key)}
              >
                {label}
              </button>
            );
          },
        }}
      >
        {citationsToLinks(text)}
      </ReactMarkdown>
    </div>
  );
}
