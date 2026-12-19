// The hospital search inside a chat reply: the same location form, hospital directory and cards as the Find Hospitals page.
// Nothing is asked of the browser and nothing is searched until the person presses the button. After an emergency it uses the
// emergency list (numbers first); a specialty the person asked about narrows the search, and if no record lists it, the page
// says so and shows the nearest hospitals instead.
import { api } from '../api.js';
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { callButtons } from './emergencyParts.js';
import { hospitalResults } from './hospitalResults.js';
import { createLocationForm } from './locationForm.js';
import { errorState, loading, notice } from './ui.js';

const originOf = (point) => (point.latitude === undefined ? null : { lat: point.latitude, lon: point.longitude });

/** step: the reply's next_step. Returns an element; it keeps its own results, so the caller should create it once per reply. */
export function chatHospitals({ step = {}, emergency = false, locate = false, region, contacts = [] }) {
  const results = h('div', { 'aria-live': 'polite' });
  const specialty = step.specialty?.directory_word ?? null;
  let run = 0;

  async function search(point, radius) {
    const mine = ++run;
    results.replaceChildren(loading('Searching the hospital directory…'));
    try {
      let found;
      let narrowed = false;
      if (emergency) {
        found = await api.emergencyNearbyHospitals({ ...point, radius_km: radius, limit: 5 });
      } else {
        const body = { ...point, radius_km: radius, limit: 5 };
        if (specialty) {
          found = await api.hospitalsNearby({ ...body, specialty });
          narrowed = (found.hospitals ?? []).length > 0;
        }
        if (!narrowed) found = await api.hospitalsNearby(body);
      }
      if (mine !== run) return;
      const about =
        specialty && !emergency && notice('info', null, narrowed
          ? `These hospitals list ${step.specialty.name.toLowerCase()} in their record. The records are unverified: ring to confirm.`
          : `No hospital record nearby lists ${step.specialty.name.toLowerCase()}. Most records have no specialty list, so this does not mean none offers it. These are the nearest hospitals: ring to ask.`);
      results.replaceChildren(...(about ? [about] : []), hospitalResults(found, { heading: 'Nearby hospitals', origin: originOf(point) }));
    } catch (e) {
      if (mine !== run || e?.kind === 'aborted') return;
      results.replaceChildren(errorState(e, { what: 'the hospital list' }), ...(emergency ? [callButtons(contacts, region())] : []));
    }
  }

  const form = createLocationForm({ submitLabel: 'Find hospitals', place: step.place, onSubmit: search, asksByItself: locate });
  const body = [
    emergency && h('p', { class: 'note' }, 'Call first. Then, if it helps, look for the nearest hospitals. None of them has confirmed that it can accept you.'),
    locate && h('p', { class: 'note' }, 'Your location is used to list the nearest hospitals, only if you allow it in your browser. If you say no, type your location instead.'),
    form.el,
    results,
  ];
  if (locate) void form.useDevice();

  if (step.optional && !emergency) {
    return h('details', { class: 'chat-finder' }, h('summary', {}, icon('pin', 16), ' Find hospitals near you'), ...body);
  }
  return h('section', { class: 'chat-finder', 'aria-label': 'Find hospitals near you' }, h('h3', {}, icon('pin', 16), emergency ? ' Nearby hospitals' : ' Find hospitals near you'), ...body);
}
