// "Where to search from": the browser's location (only after the person presses the button and the browser asks), or a location typed in
// words (an area, a city or a PIN code), plus a search radius. The position is held only while the request is made: it is not stored, and it is sent in the
// request body, never in the address.
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { GeoError, getPosition } from '../lib/geolocation.js';
import { field, notice } from './ui.js';

export const RADII_KM = [5, 10, 25, 50, 100];

const GEO_TEXT = {
  denied: 'Location access is blocked for this page. Allow it in your browser settings, or type your location instead.',
  unavailable: 'Your device could not work out where you are. Turn on Location in your device settings, or type your location instead.',
  timeout: 'Finding your location took too long. Make sure Location is turned on, or type your location instead.',
  insecure: 'Browsers only share a location with secure pages (HTTPS, or localhost). Type your location instead.',
  unsupported: 'This browser cannot share its location. Type your location instead.',
};

/**
 * onSubmit(point, radiusKm) runs the search and returns a promise; the form stays busy until it settles.
 * point is { latitude, longitude } (from the device) or { location_text } (typed). `extra` are more fields (specialty, type ...) placed above the button.
 * Returns { el, setError(text), values() } where values() reads the extra fields' radius.
 */
export function createLocationForm({ submitLabel = 'Search', extra = [], onSubmit, modes = ['device', 'manual'], place = '', asksByItself = false }) {
  let mode = place && modes.includes('manual') ? 'manual' : modes[0]; // a place named in a question is filled in, and can be changed
  let busy = false;

  const MODE_LABEL = { device: 'Use my current location', manual: 'Type my location' };

  const errorHost = h('div', { 'aria-live': 'polite' });
  const typed = h('input', { type: 'text', autocomplete: 'off', maxlength: '120', placeholder: 'Koramangala, Bengaluru or 560034', value: place || '' });
  const radius = h('select', {}, RADII_KM.map((km) => h('option', { value: String(km), selected: km === 10 }, `${km} km`)));

  const panels = {
    device: h('p', { class: 'note' }, asksByItself ? 'Your browser asks for your permission before your location is read.' : 'Your browser will ask for permission when you press the button. Nothing is requested before that.'),
    manual: field('Your location', typed, 'An area, a city or a 6-digit PIN code. A PIN code is searched here without any outside service and is approximate. A place name is looked up with OpenStreetMap, which receives only the words you typed.'),
  };

  const radios = modes.map((m) =>
    h(
      'label',
      { class: 'radio' },
      h('input', {
        type: 'radio',
        name: 'where',
        value: m,
        checked: m === mode,
        onchange: () => {
          mode = m;
          sync();
        },
      }),
      h('span', {}, MODE_LABEL[m]),
    ),
  );

  const button = h('button', { type: 'submit', class: 'btn primary' }, icon('search', 16), ` ${submitLabel}`);
  const status = h('p', { class: 'note', role: 'status' });

  const el = h(
    'form',
    {
      class: 'search-form',
      novalidate: true,
      onsubmit: (e) => {
        e.preventDefault();
        void submit();
      },
    },
    h('fieldset', { class: 'radios' }, h('legend', {}, 'Where to search from'), radios),
    modes.map((m) => h('div', { 'data-panel': m }, panels[m])),
    field('Search radius', radius),
    extra,
    errorHost,
    h('div', { class: 'form-actions' }, button, status),
  );

  function sync() {
    for (const m of modes) el.querySelector(`[data-panel="${m}"]`).hidden = m !== mode;
  }
  sync();

  function setError(text) {
    errorHost.replaceChildren(...(text ? [notice('warn', null, text)] : []));
  }
  function setBusy(on, text = '') {
    busy = on;
    button.disabled = on;
    status.textContent = on ? text : '';
  }

  /** The position the person chose, or a message saying why not. Never guesses. */
  async function resolve() {
    if (mode === 'device') {
      setBusy(true, 'Waiting for your browser to share your location…');
      try {
        const p = await getPosition({ highAccuracy: false, timeoutMs: 10_000 });
        return { point: { latitude: p.lat, longitude: p.lon } };
      } catch (e) {
        return { error: GEO_TEXT[e instanceof GeoError ? e.code : 'unavailable'] };
      }
    }
    const value = typed.value.trim().replace(/\s+/g, ' ');
    if (value.length < 2) return { error: 'Type an area, a city or a 6-digit PIN code.' };
    if (value.length > 120) return { error: 'That is too long: use at most 120 characters.' };
    return { point: { location_text: value } };
  }

  async function submit() {
    if (busy) return;
    setError('');
    const { point, error } = await resolve();
    if (!point) {
      setBusy(false);
      setError(error);
      return;
    }
    setBusy(true, 'Searching…');
    try {
      await onSubmit(point, Number(radius.value));
    } finally {
      setBusy(false);
    }
  }

  /** Searches from the device's position without a press of the button: the browser still asks the person for permission first. */
  async function useDevice() {
    if (!modes.includes('device')) return;
    mode = 'device';
    const radio = el.querySelector('input[value="device"]');
    if (radio) radio.checked = true;
    sync();
    await submit();
  }

  return { el, setError, useDevice, radius: () => Number(radius.value) };
}
