// A list of hospitals from /api/hospitals/nearby or /api/emergency/nearby-hospitals: what was searched, the cards, an optional map,
// and what the list does not tell you. An empty list says so plainly and never suggests that the area has no hospital.
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { attribution } from './facilityList.js';
import { hospitalCard, LIST_NOTES } from './hospitalCard.js';
import { emptyState } from './ui.js';

/**
 * result: the server's answer ({ hospitals, total_results, returned, search_radius_km, location_approximate, notes }).
 * origin: { lat, lon } of the searched point if the page has it (it is never read from the server's answer, which never echoes a position).
 */
export function hospitalResults(result, { origin = null, heading = 'Hospitals found', linkDetails = true } = {}) {
  const list = Array.isArray(result.hospitals) ? result.hospitals : [];
  const km = result.search_radius_km;
  if (list.length === 0) {
    return emptyState(`No hospital recorded within ${km} km`, 'The directory can be incomplete in some areas, so this does not mean there is no hospital nearby. Try a larger radius, or use a maps search.');
  }
  const total = result.total_results ?? list.length;

  const mapHost = h('div');
  let destroyMap = null;
  const mappable = list.some((x) => Number.isFinite(x.latitude) && Number.isFinite(x.longitude));
  const toggle = h(
    'button',
    {
      type: 'button',
      class: 'btn small',
      'aria-expanded': 'false',
      onclick: () => {
        const opening = toggle.getAttribute('aria-expanded') !== 'true';
        toggle.setAttribute('aria-expanded', String(opening));
        toggle.replaceChildren(icon('map', 16), opening ? ' Hide map' : ' Show on map');
        if (!opening) {
          destroyMap?.();
          destroyMap = null;
          mapHost.replaceChildren();
          return;
        }
        const box = h('div', { class: 'map', role: 'img', 'aria-label': 'Map of the numbered hospitals in the list' });
        const loadingNote = h('p', { class: 'note' }, 'Loading the map…');
        mapHost.replaceChildren(h('div', { class: 'map-wrap' }, loadingNote, box, h('p', { class: 'note' }, "The map pictures come from OpenStreetMap's servers, which can see the area you are looking at.")));
        const points = list.map((x) => ({ name: x.name, lat: x.latitude, lon: x.longitude })); // a record without a position is skipped by the map; its number still matches the list
        import('./nearbyMap.js')
          .then((m) => m.mountMap(box, { facilities: points, origin, originLabel: 'Search point' }))
          .then((destroy) => {
            loadingNote.remove();
            if (toggle.getAttribute('aria-expanded') === 'true') destroyMap = destroy;
            else destroy();
          })
          .catch(() => {
            loadingNote.textContent = 'The map could not be loaded. The list above has everything you need.';
          });
      },
    },
    icon('map', 16),
    ' Show on map',
  );

  return h(
    'section',
    { class: 'results', 'aria-label': heading },
    h('h2', {}, heading),
    h(
      'p',
      { class: 'results-summary' },
      `Showing ${list.length} of ${total} within ${km} km${result.location_name ? ` of ${result.location_name}` : ''}, `,
      result.emergency_listed_first > 0 ? 'those whose record lists an emergency service first (unverified), then nearest first (straight-line distance).' : 'nearest first (straight-line distance).',
      result.location_approximate && ' The search point is approximate: it is the middle of the hospitals recorded with this PIN code.',
    ),
    h('ol', { class: 'facility-list' }, list.map((x, i) => hospitalCard(x, { index: i, link: linkDetails }))),
    h('ul', { class: 'list-notes' }, LIST_NOTES.map((n) => h('li', {}, n))),
    h('div', { class: 'places-footer' }, attribution('OpenStreetMap contributors and facility survey lists'), mappable && toggle),
    mappable && mapHost,
  );
}
