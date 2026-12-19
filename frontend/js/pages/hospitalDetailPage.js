// Everything the directory records about one hospital (Phase 8), shown with its verification status. "Not recorded" stays "not recorded".
import { api } from '../api.js';
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { statusBanner } from '../components/chrome.js';
import { addressLine, emergencyText, LIST_NOTES } from '../components/hospitalCard.js';
import { emptyState, errorState, facts, loading, notice, pageHead, verificationTag } from '../components/ui.js';
import { displayUrl, safeHref, telHref } from '../lib/format.js';
import { humanize } from '../lib/text.js';
import { hrefFor } from '../router.js';

/** ctx: { health, region, query: { id } }. */
export function hospitalDetailPage({ health, region, query }) {
  const id = query.id ?? '';
  const bannerHost = h('div');
  const body = h('div', {}, loading('Loading the hospital record…'));
  const ctrl = new AbortController();
  let alive = true;
  const renderBanner = () => {
    const b = statusBanner(health.get(), region.get());
    bannerHost.replaceChildren(...(b ? [b] : []));
  };
  renderBanner();

  function recordView(x) {
    const phones = Array.isArray(x.phones_all) && x.phones_all.length ? x.phones_all : x.phone ? [x.phone] : [];
    const call = telHref(x.call_url);
    const directions = safeHref(x.directions_url);
    const website = safeHref(x.website);
    const osm = safeHref(x.map_url);
    const source = safeHref(x.source_url);
    const em = emergencyText(x.emergency_services);
    return h(
      'div',
      {},
      facts(
        [
          ['Recorded type', x.hospital_type && x.hospital_type !== 'Unknown' ? x.hospital_type : null],
          ['Address', addressLine(x) || null],
          ['Phone', phones.length ? phones.join(', ') : null],
          ['Website', website ? h('a', { href: website, target: '_blank', rel: 'noopener noreferrer' }, displayUrl(website)) : null],
          ['Opening hours', x.opening_hours],
          ['Specialties recorded', Array.isArray(x.specialties) && x.specialties.length ? x.specialties.map(humanize).join(', ') : null],
          ['Emergency service', em.text],
          ['Verification', verificationTag(x.verification_status)],
          ['Source', source ? h('a', { href: source, target: '_blank', rel: 'noopener noreferrer' }, x.source || 'Record') : x.source],
          ['Licence', x.source_license],
          ['Record last edited at the source', x.source_last_edit],
        ],
        { missing: 'Not recorded' },
      ),
      x.opening_hours_note && h('p', { class: 'note' }, x.opening_hours_note),
      Number.isFinite(x.latitude) ? null : h('p', { class: 'note' }, 'This record has no usable position, so it cannot be shown on a map.'),
      h(
        'div',
        { class: 'facility-actions' },
        call && h('a', { class: 'btn', href: call }, icon('phone', 16), ' Call hospital'),
        directions && h('a', { class: 'btn primary', href: directions, target: '_blank', rel: 'noopener noreferrer' }, icon('directions', 16), ' Directions'),
        osm && h('a', { class: 'btn ghost', href: osm, target: '_blank', rel: 'noopener noreferrer' }, icon('map', 16), ' View on OpenStreetMap'),
      ),
      h('ul', { class: 'list-notes' }, [...LIST_NOTES, ...(x.notes ?? [])].map((n) => h('li', {}, n))),
    );
  }

  async function load() {
    if (!id) {
      body.replaceChildren(emptyState('No hospital chosen', 'Open a hospital from the search results.'));
      return;
    }
    body.replaceChildren(loading('Loading the hospital record…'));
    try {
      const { hospital } = await api.hospital(id, ctrl.signal);
      if (!alive) return;
      body.replaceChildren(
        h('h2', { class: 'detail-name' }, hospital.name),
        recordView(hospital),
        notice('warn', 'Call the hospital to confirm', 'Nothing on this page confirms that this hospital is open, has beds or doctors, or can accept an emergency patient. In an emergency call 112 first.'),
      );
      document.title = `${hospital.name} · HealthAssist AI`;
    } catch (e) {
      if (!alive || e?.kind === 'aborted') return;
      body.replaceChildren(errorState(e, { what: 'this hospital', onRetry: () => void load() }), h('p', {}, h('a', { href: hrefFor('hospitals') }, 'Back to the hospital search')));
    }
  }
  void load();

  const unsubscribe = [health.subscribe(renderBanner), region.subscribe(renderBanner)];
  const el = h('div', {}, bannerHost, h('div', { class: 'page narrow' }, pageHead({ title: 'Hospital details', lead: 'What the directory records about this hospital. Every record is unverified.' }), body));
  return {
    el,
    destroy() {
      alive = false;
      unsubscribe.forEach((fn) => fn());
      ctrl.abort();
    },
  };
}
