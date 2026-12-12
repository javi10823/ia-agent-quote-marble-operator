/**
 * Texto de Valentina con formato mínimo y seguro: negrita, cursiva, listas, saltos de línea y
 * tablas (que pasan a filas «a · b · c»). Todo se arma como elementos de React: nunca hay
 * HTML crudo, así que un `<img onerror>` del modelo sale escapado como texto.
 */
import React, { type ReactNode } from "react";

type Block =
  | { kind: "p"; lines: string[] }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[] };

const UL = /^\s*[-*•]\s+(.*)$/;
const OL = /^\s*\d+[.)]\s+(.*)$/;
const TABLE_SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

/** `|a|b|` → `a · b`; separadores de tabla se descartan (null). */
function tableRow(line: string): string | null {
  if (!line.includes("|")) return line;
  if (TABLE_SEP.test(line)) return null;
  const cells = line
    .split("|")
    .map((c) => c.trim())
    .filter(Boolean);
  return cells.join(" · ");
}

export function parseBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  for (const raw of (text || "").replace(/\r\n/g, "\n").split("\n")) {
    let line = raw.replace(/^\s*#{1,6}\s+/, "**") ; // títulos → negrita
    if (line.startsWith("**") && !line.slice(2).includes("**")) line = `${line}**`;
    const row = tableRow(line);
    if (row === null) continue;
    line = row;
    const ul = UL.exec(line);
    const ol = ul ? null : OL.exec(line);
    const last = blocks[blocks.length - 1];
    if (ul) {
      if (last?.kind === "ul") last.items.push(ul[1]);
      else blocks.push({ kind: "ul", items: [ul[1]] });
    } else if (ol) {
      if (last?.kind === "ol") last.items.push(ol[1]);
      else blocks.push({ kind: "ol", items: [ol[1]] });
    } else if (line.trim() === "") {
      blocks.push({ kind: "p", lines: [] }); // separador de párrafo
    } else if (last?.kind === "p" && last.lines.length > 0) {
      last.lines.push(line);
    } else if (last?.kind === "p") {
      last.lines.push(line);
    } else {
      blocks.push({ kind: "p", lines: [line] });
    }
  }
  return blocks.filter((b) => b.kind !== "p" || b.lines.length > 0);
}

const INLINE = /(\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*)/g;

export function inline(text: string): ReactNode[] {
  return text.split(INLINE).map((part, i) => {
    if (/^\*\*[^*]+\*\*$/.test(part) || /^__[^_]+__$/.test(part)) {
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    }
    if (/^\*[^*\s][^*]*\*$/.test(part)) return <em key={i}>{part.slice(1, -1)}</em>;
    return part;
  });
}

export function RichText({ text }: { text: string }) {
  const blocks = parseBlocks(text);
  return (
    <>
      {blocks.map((b, i) => {
        if (b.kind === "ul")
          return (
            <ul key={i} style={{ margin: "4px 0", paddingLeft: 18 }}>
              {b.items.map((it, j) => (
                <li key={j}>{inline(it)}</li>
              ))}
            </ul>
          );
        if (b.kind === "ol")
          return (
            <ol key={i} style={{ margin: "4px 0", paddingLeft: 20 }}>
              {b.items.map((it, j) => (
                <li key={j}>{inline(it)}</li>
              ))}
            </ol>
          );
        return (
          <p key={i} style={{ margin: "0 0 6px" }}>
            {b.lines.map((l, j) => (
              <span key={j}>
                {j > 0 && <br />}
                {inline(l)}
              </span>
            ))}
          </p>
        );
      })}
    </>
  );
}
