// One hospital from the Phase 8 directory (or the Phase 11 emergency list, which spells two fields differently).
// What the card never does: call a hospital "open", "operational", "best" or "safest", turn a missing value into "no", or show a
// phone link for a record without a phone number. Everything is text; links are checked (see lib/format.js).
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { displayUrl, formatDistance, safeHref, telHref } from '../lib/format.js';
import { humanize } from '../lib/text.js';
import { hrefFor } from '../router.js';
import { verificationTag } from './ui.js';

const unique = (list) => [...new Set(list.filter(Boolean))];

/** "Bengaluru, Karnataka 560001": only what the record has. */
export function addressLine(x) {
  const place = unique([x.address, x.city, x.district, x.state].map((v) => (typeof v === 'string' ? v.trim() : '')));
  const text = place.join(', ');
  return [text, x.pincode].filter(Boolean).join(' ');
}

/** What the directory says about an emergency department, in words that keep "unknown" separate from "no". */
export function emergencyText(value) {
  const per = typeof value === 'string' ? value : (value?.per_source ?? 'unknown');
  if (per === 'yes_per_source') return { tone: 'info', text: 'Source lists an emergency service (unverified)' };
  if (per === 'no_per_source') return { tone: 'muted', text: 'Source lists no emergency service (unverified)' };
  return { tone: 'muted', text: 'Emergency service not recorded' };
}

const typeText = (t) => (t && t !== 'Unknown' ? `Recorded type: ${t}` : 'Type not recorded');

export function hospitalCard(x, { index, link = true } = {}) {
  const call = telHref(x.call_url);
  const directions = safeHref(x.directions_url);
  const source = safeHref(x.source_url);
  const specialties = Array.isArray(x.specialties) ? x.specialties : [];
  const hasPlace = Number.isFinite(x.latitude) && Number.isFinite(x.longitude);
  const em = emergencyText(x.emergency_services);
  const address = addressLine(x);
  const shown = specialties.slice(0, 8);
  return h(
    'li',
    { class: 'facility hospital' },
    h(
      'div',
      { class: 'facility-head' },
      index !== undefined && h('span', { class: 'facility-n', 'aria-hidden': 'true' }, String(index + 1)),
      h(
        'div',
        { class: 'facility-title' },
        h('h3', {}, x.name || 'Unnamed facility'),
        Number.isFinite(x.distance_km) && h('p', { class: 'facility-dist' }, h('strong', {}, formatDistance(x.distance_km)), ' straight-line distance', x.direction && ` (${x.direction} of the search point)`),
      ),
    ),
    h('ul', { class: 'chips' }, h('li', { class: 'chip' }, typeText(x.hospital_type ?? x.recorded_type)), h('li', { class: `chip ${em.tone}` }, em.text), h('li', {}, verificationTag(x.verification_status))),
    address && h('p', { class: 'facility-address' }, address),
    h('p', { class: 'facility-line' }, h('strong', {}, 'Phone: '), call && x.phone ? x.phone : h('span', { class: 'muted' }, 'No phone number recorded')),
    h(
      'p',
      { class: 'facility-line' },
      h('strong', {}, 'Specialties recorded: '),
      shown.length ? [shown.map(humanize).join(', '), specialties.length > shown.length ? ` and ${specialties.length - shown.length} more` : ''] : h('span', { class: 'muted' }, 'None recorded'),
    ),
    !hasPlace && h('p', { class: 'note' }, 'This record has no usable position, so it is not shown on the map and has no directions link.'),
    Array.isArray(x.possible_duplicates) && x.possible_duplicates.length > 0 && h('p', { class: 'note' }, `Possibly listed more than once (${x.possible_duplicates.length} similar record${x.possible_duplicates.length === 1 ? '' : 's'}).`),
    h(
      'div',
      { class: 'facility-actions' },
      call && h('a', { class: 'btn small', href: call }, icon('phone', 16), ' Call hospital'),
      directions && h('a', { class: 'btn small primary', href: directions, target: '_blank', rel: 'noopener noreferrer' }, icon('directions', 16), ' Directions'),
      link && x.hospital_id && h('a', { class: 'btn small ghost', href: hrefFor('hospital', { id: x.hospital_id }) }, icon('info', 16), ' Details'),
      source && h('a', { class: 'btn small ghost', href: source, target: '_blank', rel: 'noopener noreferrer', title: displayUrl(source) }, icon('external', 16), ` Source: ${x.source || 'record'}`),
    ),
  );
}

/** The labels used wherever a list of hospitals is shown: what the list is and is not. */
export const LIST_NOTES = [
  'Distances are straight lines, so the trip by road can be longer. The directions link gives the real route.',
  'Every record is unverified. Names, phone numbers and services can be wrong or out of date. Call before you travel.',
  'A hospital being listed here does not mean it is open, has space or can treat your problem.',
];
