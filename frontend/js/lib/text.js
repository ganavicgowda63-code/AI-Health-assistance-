// Turns a reply's plain text into blocks the page can lay out, and finds links and [n] citation markers inside a line.
// Nothing here is ever treated as HTML: the blocks hold text, and the page builds elements from them.

const BULLET = /^[-•*] +(.*)$/;
const NUMBERED = /^\d+[.)] +(.*)$/;

/** Splits text into paragraphs ({type:'p'}), bullet lists ({type:'ul'}) and numbered lists ({type:'ol'}). */
export function toBlocks(text) {
  const paragraphs = String(text ?? '')
    .replace(/\r\n?/g, '\n')
    .trim()
    .split(/\n{2,}/)
    .map((p) => p.trim())
    .filter(Boolean);
  const out = [];
  for (const paragraph of paragraphs) out.push(...lineBlocks(paragraph.split('\n')));
  return out;
}

/** Runs of "- " lines become a list, runs of "1. " lines a numbered list, everything else stays a paragraph. */
function lineBlocks(lines) {
  const out = [];
  let run = null;
  const flush = () => {
    if (!run) return;
    out.push(run.type === 'p' ? { type: 'p', text: run.items.join('\n') } : { type: run.type, items: run.items });
    run = null;
  };
  for (const line of lines) {
    const bullet = BULLET.exec(line);
    const numbered = bullet ? null : NUMBERED.exec(line);
    const type = bullet ? 'ul' : numbered ? 'ol' : 'p';
    const content = bullet?.[1] ?? numbered?.[1] ?? line;
    if (!run || run.type !== type) {
      flush();
      run = { type, items: [] };
    }
    run.items.push(content);
  }
  flush();
  return out;
}

const INLINE = /(https?:\/\/[^\s<>"']+)|\[(\d{1,2})\]/g;

/** Splits a line into plain text, links and citation markers like [2]. A "[7]" with no source 7 stays plain text. */
export function tokenizeInline(text, citable) {
  const parts = [];
  let last = 0;
  for (const m of text.matchAll(INLINE)) {
    const at = m.index ?? 0;
    let raw = m[0];
    let end = at + raw.length;
    if (m[1]) {
      const trimmed = raw.replace(/[.,;:!?)\]]+$/, ''); // sentence punctuation after a link is not part of it
      end -= raw.length - trimmed.length;
      raw = trimmed;
    } else if (!citable.has(Number(m[2]))) {
      continue;
    }
    if (at > last) parts.push({ type: 'text', text: text.slice(last, at) });
    parts.push(m[1] ? { type: 'link', href: raw, text: raw } : { type: 'cite', n: Number(m[2]) });
    last = end;
  }
  if (last < text.length) parts.push({ type: 'text', text: text.slice(last) });
  return parts;
}

/** "headache_and_fever" -> "headache and fever". Category and specialty names come from the server with underscores. */
export const humanize = (value) => String(value ?? '').replace(/_/g, ' ');
