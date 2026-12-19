// The dashboard: where to go. Nothing on it is a figure typed in here, so nothing can be an invented statistic.
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { callButtons } from '../components/emergencyParts.js';
import { hrefFor } from '../router.js';

const TILES = [
  { route: 'assistant', icon: 'chat', title: 'AI Health Assistant', text: 'Ask a health question or describe a symptom. Emergency warning signs are checked first, on every message.' },
  { route: 'emergency', icon: 'alert', title: 'Emergency Assistance', text: 'Verified emergency numbers with their sources, short instructions and the nearest hospitals.', tone: 'danger' },
  { route: 'assistant', icon: 'heartpulse', title: 'Symptom Information', text: 'Describe symptoms and see what the assistant understood. You get general information, never a diagnosis.' },
  { route: 'assistant', icon: 'doc', title: 'Medical Knowledge', text: 'Answers are built from WHO, NHS, MedlinePlus and NIH pages and list the sources and their dates.' },
  { route: 'hospitals', icon: 'pin', title: 'Find Nearby Hospitals', text: 'Search the hospital directory from your location, or type an area, city or PIN code.' },
  { route: 'ambulance', icon: 'ambulance', title: 'Ambulance Information', text: 'The numbers to call and what this site cannot do: no dispatch, booking or tracking.' },
];

/** ctx: { region, auth }. */
export function homePage({ region, auth }) {
  const emergencyHost = h('div');
  const welcomeName = h('span', {});

  const drawEmergency = () => emergencyHost.replaceChildren(callButtons([], region.get()));
  drawEmergency();
  const drawWelcome = () => {
    const u = auth.get().user;
    welcomeName.textContent = u ? `Welcome, ${u.name.split(' ')[0]}.` : 'Welcome.';
  };
  drawWelcome();

  const hero = h(
    'section',
    { class: 'dash-hero', 'aria-labelledby': 'page-title' },
    h('p', { class: 'eyebrow' }, welcomeName),
    h('h1', { id: 'page-title', tabindex: '-1' }, 'HealthAssist AI'),
    h('p', { class: 'hero-lead' }, 'Health questions answered from WHO, NHS, MedlinePlus and NIH pages, a check for emergency warning signs, and a hospital search. An educational prototype: it cannot diagnose, and it cannot call or send help.'),
    h('div', { class: 'hero-cta' }, h('a', { class: 'btn primary big', href: hrefFor('assistant') }, icon('chat', 20), ' Ask a health question'), h('a', { class: 'btn outline big', href: hrefFor('hospitals') }, icon('pin', 20), ' Find hospitals')),
  );

  const emergency = h(
    'section',
    { class: 'callout danger dash-emergency', 'aria-labelledby': 'dash-emergency-title' },
    h('h2', { id: 'dash-emergency-title', class: 'callout-title' }, icon('alert', 20), ' In an emergency, call now'),
    emergencyHost,
    h('p', { class: 'note' }, 'You must place the call yourself; a button only opens your phone. This site cannot contact emergency services or send an ambulance. ', h('a', { href: hrefFor('emergency') }, 'Emergency numbers, sources and nearby hospitals')),
  );

  const tiles = h(
    'section',
    { class: 'section', 'aria-labelledby': 'tiles-title' },
    h('h2', { id: 'tiles-title', class: 'section-title' }, 'What you can do here'),
    h(
      'ul',
      { class: 'tiles' },
      TILES.map((t) => h('li', {}, h('a', { class: `tile${t.tone ? ` ${t.tone}` : ''}`, href: hrefFor(t.route) }, h('span', { class: 'tile-icon' }, icon(t.icon, 24)), h('span', { class: 'tile-title' }, t.title), h('span', { class: 'tile-text' }, t.text)))),
    ),
  );

  const unsubscribe = [region.subscribe(drawEmergency), auth.subscribe(drawWelcome)];

  return {
    el: h('div', { class: 'page dashboard' }, hero, emergency, tiles),
    destroy() {
      unsubscribe.forEach((fn) => fn());
    },
  };
}
