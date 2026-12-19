// Small reusable pieces shared by every page: headings, notices, status tags, empty and error states, loading, facts, buttons.
// Everything that comes from the server is added as text, never as HTML.
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { describeRequestError } from '../lib/messages.js';

/** The title block at the top of a page. The h1 carries the id the router focuses after a page change. */
export function pageHead({ title, lead, tools }) {
  return h('div', { class: 'page-head row' }, h('div', {}, h('h1', { id: 'page-title', tabindex: '-1' }, title), lead && h('p', {}, lead)), tools && h('div', { class: 'page-tools' }, tools));
}

/** A boxed message. tone: info | warn | danger | ok. Danger and warn use role="alert" so they are announced. */
export function notice(tone, title, ...body) {
  const loud = tone === 'danger' || tone === 'warn';
  return h(
    'div',
    { class: `callout ${tone}`, role: loud ? 'alert' : 'note' },
    title && h('p', { class: 'callout-title' }, tone === 'info' || tone === 'ok' ? icon('info', 18) : icon('alert', 20), ` ${title}`),
    body.map((b) => (typeof b === 'string' ? h('p', {}, b) : b)),
  );
}

/** A short label with a colour and a word. The word always says what it means: colour is never the only signal. */
export function tag(tone, text) {
  return h('span', { class: `tag ${tone}` }, text);
}

export function loading(text = 'Loading…') {
  return h('div', { class: 'loading', role: 'status' }, h('span', { class: 'spinner', 'aria-hidden': 'true' }), h('span', {}, text));
}

/** What a list or section shows when the server has nothing to give: says why, and never invents an example. */
export function emptyState(title, text) {
  return h('div', { class: 'empty-state' }, h('p', { class: 'empty-title' }, title), text && h('p', {}, text));
}

/**
 * A failed request, explained without technical details. `what` is a noun phrase ("the hospital list").
 * onRetry adds a "Try again" button where repeating the same request can help.
 */
export function errorState(error, { what = 'this information', onRetry } = {}) {
  const d = describeRequestError(error, what);
  return h(
    'div',
    { class: `callout ${d.tone}`, role: 'alert' },
    h('p', { class: 'callout-title' }, icon('alert', 20), ` ${d.title}`),
    h('p', {}, d.message),
    d.retry && onRetry && h('button', { type: 'button', class: 'btn small', onclick: onRetry }, icon('refresh', 16), ' Try again'),
  );
}

/** A definition list of facts. Rows with a null value are skipped unless `missing` says what to show: "Not recorded", never a guess. */
export function facts(rows, { missing } = {}) {
  const shown = rows.filter(([, v]) => (v !== null && v !== undefined && v !== '') || missing);
  if (shown.length === 0) return null;
  return h('dl', { class: 'facts' }, shown.map(([k, v]) => h('div', { class: 'fact' }, h('dt', {}, k), h('dd', {}, v === null || v === undefined || v === '' ? h('span', { class: 'muted' }, missing) : v))));
}

/** A plain section with a heading, used to lay out page bodies. */
export function section(title, ...children) {
  return h('section', { class: 'block' }, title && h('h2', {}, title), children);
}

/** A labelled form field. `control` is an input, select or textarea; `hint` is optional help text tied to it. */
let fieldCounter = 0;
export function field(label, control, hint) {
  const id = control.id || `f${++fieldCounter}`;
  control.id = id;
  const hintEl = hint ? h('span', { class: 'field-hint', id: `${id}-hint` }, hint) : null;
  if (hintEl) control.setAttribute('aria-describedby', hintEl.id);
  return h('div', { class: 'field' }, h('label', { for: id }, label), control, hintEl);
}

export const optionsOf = (list) => list.map(([value, label]) => h('option', { value }, label));

/** Verification: only the word "Verified" is positive; everything else is shown as the weaker thing it is. */
export function verificationTag(status) {
  if (status === 'verified') return tag('ok', 'Verified');
  if (status === 'expired') return tag('warn', 'Expired');
  return tag('muted', 'Unverified');
}
