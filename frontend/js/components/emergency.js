import { REGIONS } from '../constants.js';
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { emergencyEntries } from '../lib/emergency.js';

/** One tap-to-call button per emergency number of the region. On a computer a tel: link opens the calling app, if there is one. */
export function dialButtons(region) {
  return h(
    'div',
    { class: 'dial-row' },
    emergencyEntries(region).map((e) =>
      h('a', { class: 'btn danger', href: `tel:${e.number}` }, icon('phone'), h('span', { class: 'dial-number' }, ` Call ${e.number}`), e.label && h('span', { class: 'dial-label' }, ` ${e.label}`)),
    ),
  );
}

/**
 * The region menu: it decides which emergency numbers are shown (in the footer, on emergency replies) and which the server uses.
 * Returns { el, setRegion(region) }.
 */
export function createRegionPicker({ region, onRegion }) {
  const select = h(
    'select',
    { onchange: () => onRegion(select.value) },
    REGIONS.map((r) => h('option', { value: r.code, selected: r.code === region }, r.label)),
  );
  return {
    el: h('label', { class: 'region-picker' }, h('span', {}, 'Region'), select),
    setRegion(next) {
      select.value = next;
    },
  };
}

