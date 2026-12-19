// Emergency assistance (Phases 3 and 11). INFORMATION ONLY: numbers with their sources, short instructions, an optional nearest-hospital
// list by straight-line distance. The page never calls anyone, never opens a call by itself and never claims an ambulance is coming.
import { api } from '../api.js';
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { callButtons, contactSources, contactsOf } from '../components/emergencyParts.js';
import { createRegionPicker } from '../components/emergency.js';
import { hospitalResults } from '../components/hospitalResults.js';
import { createLocationForm } from '../components/locationForm.js';
import { errorState, field, loading, notice, pageHead, section } from '../components/ui.js';
import { statusBanner } from '../components/chrome.js';
import { hrefFor } from '../router.js';

/** ctx: { health, region }. */
export function emergencyPage({ health, region }) {
  const bannerHost = h('div');
  const picker = createRegionPicker({ region: region.get(), onRegion: region.set });
  const contactsHost = h('div', {}, loading('Loading the verified emergency numbers…'));
  const checkResult = h('div', { 'aria-live': 'polite' });
  const nearbyResult = h('div', { 'aria-live': 'polite' });
  let alive = true;
  const ctrls = new Set();
  const signal = () => {
    const c = new AbortController();
    ctrls.add(c);
    return c.signal;
  };
  let contacts = [];

  const renderBanner = () => {
    const b = statusBanner(health.get(), region.get());
    bannerHost.replaceChildren(...(b ? [b] : []));
  };
  renderBanner();

  // ---- the numbers: the server's verified list, or the page's built-in list for the region if the server cannot be reached
  function drawContacts(data, failed) {
    contacts = data ? contactsOf(data) : [];
    contactsHost.replaceChildren(
      h(
        'div',
        { class: 'callout danger emergency-panel', role: 'alert' },
        h('p', { class: 'callout-title' }, icon('alert', 20), ' If anyone may be in danger, call now'),
        h('p', { class: 'emergency-lead' }, 'Do not wait for this page, a search or a reply. You must make the call yourself: a button only opens your phone.'),
        callButtons(contacts, region.get()),
        failed && h('p', { class: 'note' }, "The server could not be reached, so these are the numbers built into this page for the region you chose. They have not been checked against the verified list just now."),
      ),
      data &&
        section(
          'Where these numbers come from',
          contactSources(contacts),
          data.last_checked && h('p', { class: 'note' }, `The list was last checked on ${data.last_checked}.`),
          h('ul', { class: 'list-notes' }, (data.notes ?? []).map((n) => h('li', {}, n))),
          data.numbers_work_everywhere === false && h('p', { class: 'note' }, 'The server reports that these numbers do not work everywhere. If one does not connect, try the other.'),
        ),
    );
  }
  api
    .emergencyContacts(signal())
    .then((data) => alive && drawContacts(data, false))
    .catch((e) => alive && e?.kind !== 'aborted' && drawContacts(null, true));

  // ---- describe what is happening: the server's emergency engine reads the original message and answers
  const message = h('textarea', { rows: '3', maxlength: '2000', placeholder: 'For example: my father has chest pain and is sweating' });
  const checkButton = h('button', { type: 'submit', class: 'btn primary' }, icon('shield', 16), ' Check this message');

  function drawAssistance(a, notChecked) {
    const emergency = a.emergency_detected === true || a.status === 'emergency';
    const list = contactsOf(a.emergency_contacts);
    checkResult.replaceChildren(
      h(
        'div',
        { class: `callout ${notChecked || emergency ? 'danger' : 'warn'}`, role: 'alert' },
        h('p', { class: 'callout-title' }, icon('alert', 20), notChecked ? ' Your message was NOT checked' : emergency ? ' Warning signs were found in your message' : ' Result of the check'),
        h('p', {}, a.message ?? ''),
        a.clarification_question && h('p', {}, a.clarification_question),
        callButtons(list.length ? list : contacts, region.get()),
        Array.isArray(a.instructions) && a.instructions.length > 0 && h('ol', { class: 'list' }, a.instructions.map((t) => h('li', {}, t))),
      ),
      h('p', { class: 'note' }, a.emergency_check?.prototype_notice ?? 'This check uses a small set of simple rules and can miss emergencies. It is never an all-clear.'),
    );
  }

  async function check() {
    const text = message.value.trim();
    if (!text) {
      checkResult.replaceChildren(notice('warn', null, 'Describe what is happening first. If it is an emergency, call now.'));
      return;
    }
    checkButton.disabled = true;
    checkResult.replaceChildren(loading('Checking…'));
    try {
      drawAssistance(await api.emergencyAssistance({ message: text }, signal()), false);
    } catch (e) {
      if (!alive || e?.kind === 'aborted') return;
      if (e?.status === 503 && e.payload?.status) drawAssistance(e.payload, true); // the check could not run: say so, with the numbers
      else checkResult.replaceChildren(errorState(e, { what: 'the check', onRetry: () => void check() }));
    } finally {
      checkButton.disabled = false;
    }
  }

  // ---- nearest hospitals: after the numbers, only when asked, only with a position the person chooses to give
  const form = createLocationForm({
    submitLabel: 'Find nearest hospitals',
    onSubmit: async (point, radius) => {
      nearbyResult.replaceChildren(loading('Searching the hospital directory…'));
      try {
        const r = await api.emergencyNearbyHospitals({ ...point, radius_km: radius, limit: 5 }, signal());
        if (!alive) return;
        nearbyResult.replaceChildren(
          Array.isArray(r.instructions) && r.instructions.length > 0 && section('While you call', h('ol', { class: 'list' }, r.instructions.map((t) => h('li', {}, t)))),
          hospitalResults(r, { heading: 'Nearest hospitals', origin: point.latitude === undefined ? null : { lat: point.latitude, lon: point.longitude } }),
          Array.isArray(r.not_confirmed) && h('div', { class: 'callout warn' }, h('p', { class: 'callout-title' }, icon('alert', 20), ' Not confirmed for any hospital here'), h('ul', {}, r.not_confirmed.map((t) => h('li', {}, t)))),
        );
      } catch (e) {
        if (!alive || e?.kind === 'aborted') return;
        nearbyResult.replaceChildren(errorState(e, { what: 'the hospital list' }), callButtons(contacts, region.get()));
      }
    },
  });

  const unsubscribe = [
    health.subscribe(renderBanner),
    region.subscribe(() => {
      picker.setRegion(region.get());
      renderBanner();
      if (contacts.length === 0) drawContacts(null, true);
    }),
  ];

  const el = h(
    'div',
    {},
    bannerHost,
    h(
      'div',
      { class: 'page narrow' },
      pageHead({ title: 'Emergency assistance', lead: 'Verified emergency numbers, short instructions and the nearest hospitals. Information only: this site cannot call or send help.', tools: picker.el }),
      contactsHost,
      section(
        'Describe what is happening',
        h('p', { class: 'muted' }, "The server's emergency rules read your message first. They are simple word-matching rules, they can miss emergencies, and no result here is an all-clear."),
        h(
          'form',
          {
            class: 'search-form',
            onsubmit: (e) => {
              e.preventDefault();
              void check();
            },
          },
          field('What is happening?', message),
          h('div', { class: 'form-actions' }, checkButton),
        ),
        checkResult,
      ),
      section('Nearest hospitals', h('p', { class: 'muted' }, 'Optional, and only after you have called. Your position is used for this search only and is not stored.'), form.el, nearbyResult),
      section('Ambulance information', h('p', {}, h('a', { class: 'btn small', href: hrefFor('ambulance') }, icon('ambulance', 16), ' Ambulance information'))),
    ),
  );

  return {
    el,
    destroy() {
      alive = false;
      unsubscribe.forEach((fn) => fn());
      ctrls.forEach((c) => c.abort());
    },
  };
}
