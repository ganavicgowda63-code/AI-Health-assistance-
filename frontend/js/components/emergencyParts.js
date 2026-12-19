// Emergency contacts, as the server supplies them (verified file, with sources and caveats), and what this site cannot do.
// A call button is a plain tel: link. Nothing here ever places a call: the person taps, and their own phone asks.
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { displayUrl, safeHref } from '../lib/format.js';
import { emergencyEntries } from '../lib/emergency.js';

/** Only digits become a tel: link, so nothing from the server can turn into another kind of link. */
const dialHref = (number) => (/^\d{3,5}$/.test(String(number ?? '')) ? `tel:${number}` : undefined);

/** One contact in a stable shape, whichever endpoint it came from (they spell "sources" differently). */
export function normaliseContact(c) {
  return {
    number: String(c.number ?? ''),
    label: c.label ?? '',
    shortLabel: c.short_label ?? '',
    scope: c.scope ?? null,
    verifiedOn: c.verified_on ?? null,
    verification: c.verification_status ?? null,
    caveat: c.caveat ?? '',
    sources: (c.official_sources ?? (c.official_source_urls ?? []).map((url) => ({ url })) ?? []).filter((s) => s && safeHref(s.url)),
  };
}

/** The contacts of a response: accepts the Phase 11 object ({contacts: [...]}) or the assistant's plain list. */
export function contactsOf(value) {
  const list = Array.isArray(value) ? value : (value?.contacts ?? []);
  return list.map(normaliseContact).filter((c) => dialHref(c.number));
}

/** The big call buttons. With no server contacts (the server could not be reached) the page's built-in numbers for the region are used. */
export function callButtons(contacts, fallbackRegion) {
  const shown = contacts.length
    ? contacts.map((c) => ({ number: c.number, text: c.shortLabel || c.label }))
    : emergencyEntries(fallbackRegion).map((e) => ({ number: e.number, text: e.label }));
  return h(
    'div',
    { class: 'dial-row' },
    shown.map((e) => h('a', { class: 'btn danger big', href: `tel:${e.number}` }, icon('phone'), h('span', { class: 'dial-number' }, ` Call ${e.number}`), e.text && h('span', { class: 'dial-label' }, ` ${e.text}`))),
  );
}

/** Where each number comes from, when it was checked and what limits it has. */
export function contactSources(contacts) {
  if (!contacts.length) return null;
  return h(
    'ul',
    { class: 'contact-sources' },
    contacts.map((c) =>
      h(
        'li',
        {},
        h('strong', {}, c.number),
        c.label && ` ${c.label}. `,
        c.verifiedOn && `Verified from official pages on ${c.verifiedOn}. `,
        c.sources.length > 0 && h('span', {}, 'Source: ', c.sources.map((s, i) => [i > 0 ? ', ' : '', h('a', { href: safeHref(s.url), target: '_blank', rel: 'noopener noreferrer' }, s.title || displayUrl(s.url))]), '.'),
        c.caveat && h('span', { class: 'caveat' }, ` ${c.caveat}`),
      ),
    ),
  );
}

