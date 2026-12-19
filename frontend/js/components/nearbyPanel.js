import { FACILITY_KINDS } from '../constants.js';
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { findNearby } from '../lib/nearbyFlow.js';
import { flowView } from './flowView.js';

/** "Find care nearby": the same search the chat does automatically in an emergency, started by hand. Returns { el, destroy }. */
export function createNearbyPanel({ getRegion }) {
  let kind = 'hospital';
  let emergencyFirst = false;
  let flow = null;
  let current = null; // the search in progress, so a newer one replaces it

  const results = h('div', { class: 'nearby-results', 'aria-live': 'polite' });
  const checkHost = h('div');
  const emergency = () => kind === 'hospital' && emergencyFirst;

  function renderResults() {
    const view = flowView({ flow, kind, emergency: emergency(), onRetry: useMyLocation });
    results.replaceChildren(...(view ? [view] : []));
  }
  function renderCheck() {
    if (kind !== 'hospital') {
      checkHost.replaceChildren();
      return;
    }
    const box = h('input', {
      type: 'checkbox',
      checked: emergencyFirst,
      onchange: () => {
        emergencyFirst = box.checked;
      },
    });
    checkHost.replaceChildren(h('label', { class: 'check' }, box, h('span', {}, 'Put hospitals with an emergency department first')));
  }

  async function run(by) {
    current?.abort();
    const mine = new AbortController();
    current = mine;
    flow = { phase: by.type === 'device' ? 'asking' : 'searching' };
    renderResults();
    const result = await findNearby({
      by,
      kind,
      emergency: emergency(),
      region: getRegion(),
      limit: 5,
      signal: mine.signal,
      onStage: (phase) => {
        if (current === mine) {
          flow = { phase };
          renderResults();
        }
      },
    });
    if (current !== mine || (!result.ok && result.reason === 'aborted')) return;
    flow = result.ok ? { phase: 'done', result } : { phase: 'failed', result };
    renderResults();
  }
  function useMyLocation() {
    void run({ type: 'device', highAccuracy: false, timeoutMs: 10_000 });
  }

  const select = h(
    'select',
    {
      onchange: () => {
        kind = select.value;
        renderCheck();
      },
    },
    FACILITY_KINDS.map((k) => h('option', { value: k.code }, k.label)),
  );
  const placeInput = h('input', {
    type: 'text',
    placeholder: 'e.g. Koramangala, Bengaluru or 560034',
    maxlength: '120',
    autocomplete: 'off',
    oninput: () => {
      searchButton.disabled = placeInput.value.trim().length < 2;
    },
  });
  const searchButton = h('button', { type: 'submit', class: 'btn wide', disabled: true }, icon('search', 16), ' Search this area');

  const el = h(
    'section',
    { class: 'nearby', 'aria-labelledby': 'nearby-title' },
    h('h2', { id: 'nearby-title' }, 'Find care nearby'),
    h('p', { class: 'muted' }, 'Hospitals, clinics, pharmacies and more, nearest first.'),
    h('label', { class: 'field' }, h('span', {}, 'What are you looking for?'), select),
    checkHost,
    h('button', { type: 'button', class: 'btn primary wide', onclick: useMyLocation }, icon('pin'), ' Use my location'),
    h('p', { class: 'or', 'aria-hidden': 'true' }, 'or'),
    h(
      'form',
      {
        class: 'place-search stacked',
        onsubmit: (e) => {
          e.preventDefault();
          if (placeInput.value.trim().length >= 2) void run({ type: 'place', place: placeInput.value.trim() });
        },
      },
      h('label', {}, h('span', {}, 'Type an area or PIN code'), placeInput),
      searchButton,
    ),
    results,
  );
  renderCheck();

  return { el, destroy: () => current?.abort() };
}
