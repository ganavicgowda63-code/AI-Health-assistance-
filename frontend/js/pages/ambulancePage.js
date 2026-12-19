// Ambulance information (Phase 11): the ambulance number from the server's verified list, with its source and limit, as a call link.
// The page never places a call, books, dispatches or tracks anything.
import { api } from '../api.js';
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { callButtons, contactSources, contactsOf } from '../components/emergencyParts.js';
import { statusBanner } from '../components/chrome.js';
import { errorState, loading, pageHead } from '../components/ui.js';

export function ambulancePage({ health, region }) {
  const bannerHost = h('div');
  const body = h('div', {}, loading('Loading the ambulance information…'));
  const ctrl = new AbortController();
  let alive = true;
  const renderBanner = () => {
    const b = statusBanner(health.get(), region.get());
    bannerHost.replaceChildren(...(b ? [b] : []));
  };
  renderBanner();

  async function load() {
    body.replaceChildren(loading('Loading the ambulance information…'));
    try {
      const status = await api.ambulanceStatus(ctrl.signal);
      if (!alive) return;
      const numbers = contactsOf(status.ambulance_numbers);
      body.replaceChildren(
        h(
          'div',
          { class: 'callout danger emergency-panel', role: 'alert' },
          h('p', { class: 'callout-title' }, icon('alert', 20), ' For an ambulance, you must call'),
          h('p', { class: 'emergency-lead' }, 'This site cannot send one. The buttons below only open your phone.'),
          callButtons(numbers, region.get()),
          contactSources(numbers),
          status.ambulance_number_note && h('p', { class: 'note' }, status.ambulance_number_note),
        ),
      );
    } catch (e) {
      if (!alive || e?.kind === 'aborted') return;
      body.replaceChildren(errorState(e, { what: 'the ambulance information', onRetry: () => void load() }), callButtons([], region.get()));
    }
  }
  void load();

  const unsubscribe = [health.subscribe(renderBanner), region.subscribe(renderBanner)];
  const el = h('div', {}, bannerHost, h('div', { class: 'page narrow' }, pageHead({ title: 'Ambulance information', lead: 'Information only. Ambulance dispatch, booking and tracking are not connected.' }), body));
  return {
    el,
    destroy() {
      alive = false;
      unsubscribe.forEach((fn) => fn());
      ctrl.abort();
    },
  };
}
