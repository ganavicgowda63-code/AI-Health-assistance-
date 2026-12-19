import { h } from '../dom.js';
import { icon } from '../icons.js';
import { emergencyEntries } from '../lib/emergency.js';
import { hrefFor } from '../router.js';

const QUICK = [
  { route: 'home', label: 'Home', icon: 'home' },
  { route: 'assistant', label: 'AI Assistant', icon: 'chat' },
  { route: 'emergency', label: 'Emergency', icon: 'alert' },
  { route: 'hospitals', label: 'Hospitals', icon: 'pin' },
  { route: 'about', label: 'About', icon: 'info' },
  { route: 'help', label: 'Help', icon: 'help' },
];

const RESOURCES = [
  { name: 'WHO', host: 'who.int', url: 'https://www.who.int' },
  { name: 'NHS', host: 'nhs.uk', url: 'https://www.nhs.uk' },
  { name: 'MedlinePlus', host: 'medlineplus.gov', url: 'https://medlineplus.gov' },
];

/** Returns { el, setRegion(region) }. The emergency numbers in the "Important" column follow the region chosen on the assistant page. */
export function createSiteFooter({ region }) {
  const numbers = h('span', { class: 'footer-numbers' });
  const fill = (r) =>
    numbers.replaceChildren(
      ...emergencyEntries(r).flatMap((e, i) => [i > 0 ? ' · ' : '', h('a', { href: `tel:${e.number}` }, `${e.number}${e.label ? ` ${e.label}` : ''}`)]),
    );
  fill(region);
  const el = h(
    'footer',
    { class: 'site-footer' },
    h(
      'div',
      { class: 'footer-grid' },
      h(
        'div',
        { class: 'footer-brand' },
        h('p', { class: 'footer-logo' }, icon('heartpulse', 30), ' HealthAssist ', h('b', {}, 'AI')),
        h('p', {}, 'General health information from public sources, an emergency warning check and a hospital directory. An educational prototype: not a medical device and not a diagnosis.'),
      ),
      h(
        'nav',
        { 'aria-label': 'Quick links' },
        h('h2', {}, 'Quick Links'),
        h('ul', {}, QUICK.map((q) => h('li', {}, h('a', { href: hrefFor(q.route) }, icon(q.icon, 16), ` ${q.label}`)))),
      ),
      h(
        'div',
        {},
        h('h2', {}, 'Resources'),
        h(
          'ul',
          {},
          RESOURCES.map((r) => h('li', {}, h('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer' }, icon('external', 16), ` ${r.name} (${r.host})`))),
        ),
      ),
      h(
        'div',
        {},
        h('h2', {}, 'Important'),
        h(
          'ul',
          { class: 'plain' },
          h('li', {}, icon('shield', 16), ' Not a diagnostic tool'),
          h('li', {}, icon('lock', 16), ' Your messages are not saved'),
          h('li', {}, icon('alert', 16), ' Seek professional care for serious symptoms'),
          h('li', { class: 'footer-emergency' }, icon('phone', 16), h('span', {}, 'In an emergency call ', numbers)),
        ),
      ),
    ),
    h(
      'div',
      { class: 'footer-bottom' },
      h('p', {}, `© ${new Date().getFullYear()} HealthAssist AI.`),
      h(
        'p',
        { class: 'footer-links' },
        h('a', { href: hrefFor('privacy') }, 'Privacy policy'),
        h('span', { 'aria-hidden': 'true' }, '|'),
        h('a', { href: hrefFor('terms') }, 'Terms and conditions'),
        h('span', { 'aria-hidden': 'true' }, '|'),
        h('a', { href: hrefFor('disclaimer') }, 'Disclaimer'),
      ),
    ),
  );
  return {
    el,
    setRegion: fill,
  };
}
