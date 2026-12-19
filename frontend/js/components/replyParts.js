import { h } from '../dom.js';
import { icon } from '../icons.js';
import { displayUrl, safeHref } from '../lib/format.js';
import { tokenizeInline } from '../lib/text.js';

/** One line of reply text: plain text, links and [n] citation markers. It is built from text nodes and elements, never from HTML. */
export function inline(text, sources) {
  const citable = new Set(sources.map((s) => s.n));
  return tokenizeInline(text, citable).map((part) => {
    if (part.type === 'text') return part.text;
    if (part.type === 'link') {
      const href = safeHref(part.href);
      return href ? h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, displayUrl(part.text)) : part.text;
    }
    const source = sources.find((s) => s.n === part.n);
    const href = safeHref(source?.url);
    return h('sup', { class: 'cite' }, href ? h('a', { href, target: '_blank', rel: 'noopener noreferrer', title: source?.title }, `[${part.n}]`) : h('span', {}, `[${part.n}]`));
  });
}

/** A paragraph or a list from lib/text.js. */
export function textBlock(block, sources = []) {
  if (block.type === 'p') return h('p', { class: 'para' }, inline(block.text, sources));
  return h(block.type, { class: 'list' }, block.items.map((item) => h('li', {}, inline(item, sources))));
}

const capitalise = (s) => s.charAt(0).toUpperCase() + s.slice(1);

/** The date a source can honestly be given: published, updated, or "no date recorded" plus when it was collected. Never invented. */
export function sourceDate(s) {
  if (s.publication_date) return `Published ${s.publication_date}`;
  if (s.last_updated) return `Last updated ${s.last_updated}`;
  return `No publication date recorded${s.collected_date ? `; collected ${s.collected_date}` : ''}`;
}

/** The sources the server actually retrieved for this answer. Nothing is added or reformatted into a source the server did not give. */
export function sourceList(sources, idPrefix) {
  if (!Array.isArray(sources) || sources.length === 0) return null;
  return h(
    'section',
    { class: 'sources', 'aria-label': 'Sources' },
    h('h3', {}, icon('link', 16), ' Sources and references'),
    h(
      'ol',
      {},
      sources.map((s) => {
        const href = safeHref(s.url);
        return h(
          'li',
          { id: `${idPrefix}-src-${s.n}` },
          h('span', { class: 'src-n' }, `[${s.n}]`),
          ' ',
          href ? h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, s.title) : h('span', {}, s.title),
          s.organization && h('span', { class: 'src-org' }, ` · ${s.organization}`),
          h('p', { class: 'src-meta' }, s.currency_note ? capitalise(s.currency_note) : sourceDate(s), !href && '. No link recorded'),
          s.license && h('p', { class: 'src-meta' }, `Licence: ${s.license}`),
          s.cited_text && h('details', {}, h('summary', {}, 'Show the passage used'), h('blockquote', {}, s.cited_text)),
        );
      }),
    ),
  );
}
