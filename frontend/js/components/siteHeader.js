import { h } from '../dom.js';
import { icon } from '../icons.js';
import { hrefFor } from '../router.js';

const NAV = [
  { route: 'home', routes: ['home'], label: 'Home', icon: 'home' },
  { route: 'assistant', routes: ['assistant'], label: 'AI Assistant', icon: 'chat' },
  { route: 'emergency', routes: ['emergency'], label: 'Emergency', icon: 'alert' },
  { route: 'hospitals', routes: ['hospitals', 'hospital'], label: 'Hospitals', icon: 'pin' },
  { route: 'ambulance', routes: ['ambulance'], label: 'Ambulance', icon: 'ambulance' },
];

/**
 * The bar at the top of every page: the logo, the pages, and the account options ("Log in" and "Sign up", or who is logged in
 * and "Log out"). Accounts are optional. Returns { el, setRoute(route), destroy() }.
 */
export function createSiteHeader({ auth, theme }) {
  let route = 'home';
  let menuOpen = false;

  const links = NAV.map((item) => ({ item, a: h('a', { class: 'nav-link', href: hrefFor(item.route) }, icon(item.icon, 18), ` ${item.label}`) }));
  const nav = h('nav', { id: 'site-nav', class: 'nav', 'aria-label': 'Main' }, h('ul', {}, links.map(({ a }) => h('li', {}, a))));

  const toggle = h('button', {
    type: 'button',
    class: 'nav-toggle',
    'aria-expanded': 'false',
    'aria-controls': 'site-nav',
    onclick: () => {
      menuOpen = !menuOpen;
      sync();
    },
  });

  // ---- the light and dark mode toggle: shows the sun in light mode and the moon in dark mode; pressing it switches at once and remembers the choice
  const themeButton = h('button', { type: 'button', class: 'theme-toggle', onclick: () => theme.toggle() });
  function syncTheme() {
    const dark = theme.get() === 'dark';
    const label = dark ? 'Switch to light mode' : 'Switch to dark mode';
    themeButton.replaceChildren(icon(dark ? 'moon' : 'sun', 20));
    themeButton.setAttribute('aria-label', label);
    themeButton.setAttribute('title', label);
  }
  const unsubscribeTheme = theme.subscribe(syncTheme);
  syncTheme();

  // ---- the account options
  const authBox = h('div', { class: 'auth-links' });
  function renderAuth() {
    const { user } = auth.get();
    authBox.replaceChildren(
      ...(user
        ? [
            h('span', { class: 'user-chip' }, icon('person', 16), ` Hi, ${user.name.split(' ')[0]}`),
            h(
              'button',
              {
                type: 'button',
                class: 'btn-logout',
                onclick: () => {
                  void auth.logout().then(() => {
                    window.location.hash = '#/';
                  });
                },
              },
              icon('logout', 16),
              ' Log out',
            ),
          ]
        : [h('a', { class: 'btn-login', href: hrefFor('login') }, 'Log in'), h('a', { class: 'btn-signup', href: hrefFor('signup') }, 'Sign up')]),
    );
  }
  const unsubscribeAuth = auth.subscribe(renderAuth);
  renderAuth();

  const el = h(
    'header',
    { class: 'site-header' },
    h(
      'div',
      { class: 'nav-inner' },
      h('a', { class: 'brand-link', href: hrefFor('home'), 'aria-label': 'HealthAssist AI, home page' }, icon('heartpulse', 32), h('span', {}, 'HealthAssist ', h('b', {}, 'AI'))),
      toggle,
      nav,
      authBox,
      themeButton,
    ),
  );

  function sync() {
    links.forEach(({ item, a }) => (item.routes.includes(route) ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
    nav.classList.toggle('open', menuOpen);
    toggle.setAttribute('aria-expanded', String(menuOpen));
    toggle.replaceChildren(icon(menuOpen ? 'close' : 'menu', 22), h('span', { class: 'sr-only' }, 'Menu'));
  }

  const closeMenu = () => {
    if (!menuOpen) return;
    menuOpen = false;
    sync();
  };
  const onKey = (e) => e.key === 'Escape' && closeMenu();
  const onDown = (e) => !el.contains(e.target) && closeMenu();
  document.addEventListener('keydown', onKey);
  document.addEventListener('mousedown', onDown);

  sync();

  return {
    el,
    setRoute(next) {
      route = next;
      menuOpen = false;
      sync();
    },
    destroy() {
      unsubscribeAuth();
      unsubscribeTheme();
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onDown);
    },
  };
}
