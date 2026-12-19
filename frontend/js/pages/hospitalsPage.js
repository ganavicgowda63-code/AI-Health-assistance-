// Hospital discovery (Phase 8): the offline hospital directory, searched by the browser's location (only on a button press) or a typed
// area, city or PIN code, with a radius and filters on what the source records. Distances are straight lines and every record is
// unverified; the page says so and never calls a hospital open or available.
import { api } from '../api.js';
import { h } from '../dom.js';
import { statusBanner } from '../components/chrome.js';
import { createRegionPicker } from '../components/emergency.js';
import { hospitalResults } from '../components/hospitalResults.js';
import { createLocationForm } from '../components/locationForm.js';
import { createNearbyPanel } from '../components/nearbyPanel.js';
import { errorState, field, loading, notice, optionsOf, pageHead, section } from '../components/ui.js';

const TYPES = [['', 'Any type'], ['Government', 'Government'], ['Private', 'Private'], ['Other', 'Other']];
const EMERGENCY = [['', 'No preference'], ['yes_per_source', 'Source lists an emergency service']];
const LIMITS = [['10', '10 results'], ['20', '20 results'], ['50', '50 results']];

/** ctx: { health, region }. Returns { el, destroy }. */
export function hospitalsPage({ health, region }) {
  const picker = createRegionPicker({ region: region.get(), onRegion: region.set });
  const bannerHost = h('div');
  const results = h('div', { 'aria-live': 'polite' });
  const panel = createNearbyPanel({ getRegion: region.get });
  let ctrl = null;

  const type = h('select', {}, optionsOf(TYPES));
  const specialty = h('input', { type: 'text', maxlength: '60', autocomplete: 'off', placeholder: 'For example cardiology' });
  const emergency = h('select', {}, optionsOf(EMERGENCY));
  const limit = h('select', {}, optionsOf(LIMITS));

  const form = createLocationForm({
    submitLabel: 'Find hospitals',
    extra: [
      h('div', { class: 'field-row' }, field('Hospital type recorded in the source', type), field('Specialty recorded in the source', specialty, 'Only hospitals whose record lists this specialty are shown. A hospital with no list is not matched, which does not mean it lacks the specialty.')),
      h('div', { class: 'field-row' }, field('Emergency service', emergency), field('How many to show', limit)),
    ],
    onSubmit: async (point, radius) => {
      ctrl?.abort();
      const mine = new AbortController();
      ctrl = mine;
      results.replaceChildren(loading('Searching the hospital directory…'));
      const body = { ...point, radius_km: radius, limit: Number(limit.value) };
      if (type.value) body.hospital_type = type.value;
      if (specialty.value.trim()) body.specialty = specialty.value.trim();
      if (emergency.value) body.emergency_services = emergency.value;
      try {
        const r = await api.hospitalsNearby(body, mine.signal);
        if (ctrl !== mine) return;
        results.replaceChildren(hospitalResults(r, { origin: point.latitude === undefined ? null : { lat: point.latitude, lon: point.longitude } }));
      } catch (e) {
        if (ctrl !== mine || e?.kind === 'aborted') return;
        results.replaceChildren(errorState(e, { what: 'the hospital list' }));
      }
    },
  });

  const renderBanner = () => {
    const banner = statusBanner(health.get(), region.get());
    bannerHost.replaceChildren(...(banner ? [banner] : []));
  };
  renderBanner();
  const unsubscribe = [
    health.subscribe(renderBanner),
    region.subscribe(() => {
      picker.setRegion(region.get());
      renderBanner();
    }),
  ];

  const el = h(
    'div',
    {},
    bannerHost,
    h(
      'div',
      { class: 'page narrow' },
      pageHead({ title: 'Find hospitals', lead: 'Search the hospital directory from your location, or type an area, city or PIN code. Nearest first, by straight-line distance.', tools: picker.el }),
      notice('info', 'About this directory', 'It lists hospitals and health facilities from OpenStreetMap and survey lists. Every record is unverified, many have no phone number or specialty, and a missing value means "not recorded", not "none". If this is an emergency, call 112 first.'),
      section('Search', form.el),
      results,
      h('details', { class: 'more-tools' }, h('summary', {}, 'Looking for a pharmacy, clinic, dentist, lab or blood bank instead?'), panel.el),
    ),
  );
  return {
    el,
    destroy() {
      unsubscribe.forEach((fn) => fn());
      ctrl?.abort();
      panel.destroy();
    },
  };
}
