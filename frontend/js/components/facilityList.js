import { h } from '../dom.js';
import { icon } from '../icons.js';
import { displayUrl, formatDistance, safeHref, telHref } from '../lib/format.js';

const OSM_COPYRIGHT = 'https://www.openstreetmap.org/copyright';

const chip = (tone, ...children) => h('li', { class: tone ? `chip ${tone}` : 'chip' }, children);

export function facilityCard(f, index) {
  const call = telHref(f.call_url);
  const directions = safeHref(f.directions_url);
  const website = safeHref(f.website);
  const phone = String(f.phone ?? '').split(';')[0]?.trim() ?? ''; // a place with no recorded phone number has null (or ''), never a made-up one
  const chips = [
    f.open_24_7 ? chip('ok', 'Open 24 hours') : f.open_now === true ? chip('ok', 'Open now') : f.open_now === false ? chip('muted', 'Closed now') : null,
    f.emergency_department === true ? chip('info', 'Emergency department') : null,
    f.emergency_department === false ? chip('warn', 'No emergency department listed') : null,
    f.rating !== null && f.rating > 0 ? chip(undefined, icon('star', 12), ` ${f.rating.toFixed(1)}${f.rating_count ? ` (${f.rating_count})` : ''}`) : null,
  ];
  return h(
    'li',
    { class: 'facility' },
    h(
      'div',
      { class: 'facility-head' },
      h('span', { class: 'facility-n', 'aria-hidden': 'true' }, String(index + 1)),
      h(
        'div',
        { class: 'facility-title' },
        h('h4', {}, f.name),
        h('p', { class: 'facility-dist' }, h('strong', {}, formatDistance(f.distance_km)), ' ', f.direction && h('span', {}, `${f.direction} of you`)),
      ),
    ),
    h('ul', { class: 'chips' }, chips),
    f.address && h('p', { class: 'facility-address' }, f.address),
    h(
      'div',
      { class: 'facility-actions' },
      call && h('a', { class: 'btn small', href: call }, icon('phone', 16), ` Call${phone ? ` ${phone}` : ''}`),
      directions && h('a', { class: 'btn small primary', href: directions, target: '_blank', rel: 'noopener noreferrer' }, icon('directions', 16), ' Directions'),
      website && h('a', { class: 'btn small ghost', href: website, target: '_blank', rel: 'noopener noreferrer', title: displayUrl(website) }, icon('external', 16), ' Website'),
    ),
  );
}

/** "Map data: OpenStreetMap contributors (via Nominatim)": the licence of the data requires showing this, with a link for OSM. */
export function attribution(source) {
  if (!source) return null;
  return h(
    'p',
    { class: 'attribution' },
    'Map data: ',
    source.split(/(OpenStreetMap contributors)/).map((part) =>
      part === 'OpenStreetMap contributors' ? h('a', { href: OSM_COPYRIGHT, target: '_blank', rel: 'noopener noreferrer' }, `© ${part}`) : h('span', {}, part),
    ),
  );
}

/** A titled list of places with the data attribution and, for open (OSM) data, an optional map. */
export function facilityList({ facilities, title, source, fallback, origin, originLabel }) {
  // Google's terms do not allow showing its place data on someone else's map, so the map is only offered for open (OSM) data
  const mappable = facilities.some((f) => Number.isFinite(f.lat) && Number.isFinite(f.lon)) && !/google/i.test(source) && facilities.every((f) => f.provider !== 'google');
  const more = safeHref(fallback?.maps_search);

  const mapHost = h('div');
  let destroyMap = null;
  const toggle = h(
    'button',
    {
      type: 'button',
      class: 'btn small ghost',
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
        const box = h('div', { class: 'map', role: 'img', 'aria-label': 'Map showing the numbered places from the list' });
        const loadingNote = h('p', { class: 'note' }, 'Loading the map…');
        mapHost.replaceChildren(
          h('div', { class: 'map-wrap' }, loadingNote, box, h('p', { class: 'note' }, "The map pictures come from OpenStreetMap's servers, which can see the area you are looking at.")),
        );
        import('./nearbyMap.js')
          .then((m) => m.mountMap(box, { facilities, origin: origin ?? null, originLabel: originLabel ?? 'Search area' }))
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
    { class: 'places', 'aria-label': title },
    h('h3', {}, title),
    h('ol', { class: 'facility-list' }, facilities.map((f, i) => facilityCard(f, i))),
    h('p', { class: 'note' }, 'Distances are in a straight line, so the trip can be longer. Opening hours may have changed: call ahead if you can.'),
    h(
      'div',
      { class: 'places-footer' },
      attribution(source),
      h(
        'div',
        { class: 'places-links' },
        mappable && toggle,
        more && h('a', { class: 'btn small ghost', href: more, target: '_blank', rel: 'noopener noreferrer' }, icon('external', 16), ' More in Google Maps'),
      ),
    ),
    mappable && mapHost,
  );
}
