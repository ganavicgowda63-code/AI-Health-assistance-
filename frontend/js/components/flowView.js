import { FACILITY_KINDS } from '../constants.js';
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { safeHref } from '../lib/format.js';
import { describeFailure } from '../lib/messages.js';
import { facilityList } from './facilityList.js';

/** A small form: type an area or a PIN code, press Search. */
export function placeSearch({ onSearch, label = 'Or type your area or PIN code' }) {
  const input = h('input', {
    type: 'text',
    placeholder: 'e.g. Koramangala, Bengaluru or 560034',
    maxlength: '120',
    autocomplete: 'off',
    oninput: () => {
      button.disabled = input.value.trim().length < 2;
    },
  });
  const button = h('button', { type: 'submit', class: 'btn small', disabled: true }, icon('search', 16), ' Search');
  return h(
    'form',
    {
      class: 'place-search',
      onsubmit: (e) => {
        e.preventDefault();
        if (input.value.trim().length >= 2) onSearch(input.value.trim());
      },
    },
    h('label', {}, h('span', {}, label), input),
    button,
  );
}

/**
 * Everything about a "find places near me" search: waiting for the browser, searching, failing in a useful way, or the results.
 * Returns null when there is nothing to show yet.
 */
export function flowView({ flow, kind, emergency = false, onRetry, onSearchPlace, title }) {
  if (!flow) return null;
  const noun = FACILITY_KINDS.find((k) => k.code === kind)?.search ?? 'places';

  if (flow.phase === 'asking') {
    return h(
      'div',
      { class: 'flow', role: 'status' },
      h('p', { class: 'flow-title' }, icon('pin'), ` Finding ${noun} near you…`),
      h('p', {}, 'Allow location access when your browser asks (and make sure Location is turned on in your device settings). It is used for this search only.'),
      onSearchPlace && placeSearch({ onSearch: onSearchPlace }),
    );
  }
  if (flow.phase === 'searching') {
    return h(
      'div',
      { class: 'flow', role: 'status' },
      h('p', { class: 'flow-title' }, h('span', { class: 'spinner', 'aria-hidden': 'true' }), ` Searching the map for ${noun}…`),
    );
  }
  if (flow.phase === 'done') {
    const r = flow.result;
    return facilityList({
      facilities: r.facilities,
      title: title ?? (emergency ? 'Nearest hospitals' : `Nearest ${noun}`),
      source: r.source,
      fallback: r.fallback,
      origin: r.origin,
      originLabel: r.originLabel,
    });
  }

  const r = flow.result;
  const maps = safeHref(r.fallback.maps_search);
  return h(
    'div',
    { class: 'flow warn', role: 'status' },
    h('p', { class: 'flow-title' }, icon('alert'), ` Couldn't show ${noun} near you`),
    h('p', {}, describeFailure(r.reason, kind, r.retryAfter)),
    emergency && h('p', { class: 'strong' }, "Don't wait for this search: call the emergency number above."),
    h(
      'div',
      { class: 'flow-actions' },
      r.reason !== 'place_not_found' && r.reason !== 'none_found' && h('button', { type: 'button', class: 'btn small', onclick: onRetry }, icon('refresh', 16), ' Try again'),
      maps && h('a', { class: 'btn small primary', href: maps, target: '_blank', rel: 'noopener noreferrer' }, icon('external', 16), ` Open ${noun} near me in Google Maps`),
    ),
    onSearchPlace && placeSearch({ onSearch: onSearchPlace }),
  );
}
