// A tiny hash router: "#/assistant", "#/hospital?id=osm-way-1" and so on. Nothing for a server to configure, and the back button works.
// Only ids and filters ever go into the address: never a message, a position or a PIN code.

const PATHS = {
  '': 'home',
  '/': 'home',
  '/assistant': 'assistant',
  '/emergency': 'emergency',
  '/hospitals': 'hospitals',
  '/hospital': 'hospital',
  '/ambulance': 'ambulance',
  '/about': 'about',
  '/help': 'help',
  '/privacy': 'privacy',
  '/terms': 'terms',
  '/disclaimer': 'disclaimer',
  '/login': 'login',
  '/signup': 'signup',
};

export function parseRoute(hash) {
  const path = hash.replace(/^#/, '').split('?')[0] ?? '';
  return PATHS[path] ?? 'home'; // an unknown address shows the home page
}

/** The "?id=..." part of the address as an object, e.g. { id: 'osm-way-1' }. */
export function parseQuery(hash) {
  const raw = hash.replace(/^#/, '').split('?')[1] ?? '';
  return Object.fromEntries(new URLSearchParams(raw));
}

export const hrefFor = (route, params) => {
  const base = route === 'home' ? '#/' : `#/${route}`;
  const q = new URLSearchParams(Object.entries(params ?? {}).filter(([, v]) => v !== undefined && v !== null && v !== ''));
  return q.toString() ? `${base}?${q}` : base;
};
