import type { CSSProperties } from "react";

/**
 * Decorative backdrop for the main panel: a fine grid that light "traces" run
 * along, a few cells that pulse, and slow aurora glows behind it all.
 *
 * Pure CSS and transform/opacity animations only, so it costs no JavaScript
 * per frame. `calm` dims it once a conversation starts so it never competes
 * with the text. Motion stops entirely under prefers-reduced-motion.
 */

// Grid line indexes (in cells) that a trace runs along, with timing in seconds.
const HORIZONTAL_TRACES = [
  { line: 3, delay: 0, duration: 9 },
  { line: 7, delay: 3.5, duration: 11 },
  { line: 12, delay: 6, duration: 10 },
  { line: 16, delay: 1.8, duration: 13 },
];

const VERTICAL_TRACES = [
  { line: 4, delay: 2.2, duration: 10 },
  { line: 11, delay: 5.5, duration: 12 },
  { line: 19, delay: 0.8, duration: 9 },
  { line: 26, delay: 7, duration: 11 },
];

// Cells (column, row) that softly light up in turn.
const PULSE_CELLS = [
  { col: 5, row: 2, delay: 0 },
  { col: 13, row: 5, delay: 1.6 },
  { col: 21, row: 3, delay: 3.1 },
  { col: 8, row: 9, delay: 4.4 },
  { col: 17, row: 11, delay: 2.4 },
  { col: 25, row: 8, delay: 5.6 },
  { col: 3, row: 14, delay: 6.8 },
  { col: 22, row: 15, delay: 0.9 },
];

type CssVars = CSSProperties & Record<`--${string}`, string | number>;

export default function LivelyBackground({ calm }: { calm: boolean }) {
  return (
    <div aria-hidden="true" className={`lively-bg ${calm ? "is-calm" : ""}`}>
      <div className="lively-aurora lively-aurora-1" />
      <div className="lively-aurora lively-aurora-2" />
      <div className="lively-aurora lively-aurora-3" />

      <div className="lively-grid">
        {PULSE_CELLS.map((cell) => (
          <span
            key={`c${cell.col}-${cell.row}`}
            className="lively-cell"
            style={{ "--col": cell.col, "--row": cell.row, "--delay": `${cell.delay}s` } as CssVars}
          />
        ))}
        {HORIZONTAL_TRACES.map((trace) => (
          <span
            key={`h${trace.line}`}
            className="lively-trace is-horizontal"
            style={
              {
                "--line": trace.line,
                "--delay": `${trace.delay}s`,
                "--duration": `${trace.duration}s`,
              } as CssVars
            }
          />
        ))}
        {VERTICAL_TRACES.map((trace) => (
          <span
            key={`v${trace.line}`}
            className="lively-trace is-vertical"
            style={
              {
                "--line": trace.line,
                "--delay": `${trace.delay}s`,
                "--duration": `${trace.duration}s`,
              } as CssVars
            }
          />
        ))}
      </div>
    </div>
  );
}
