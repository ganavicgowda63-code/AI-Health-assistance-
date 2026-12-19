// The colour theme: "light" or "dark". The choice is the one thing kept in this browser besides the region (localStorage, key below).
// With no saved choice the system setting decides, and follows it if it changes. js/theme-init.js has already set <html data-theme> before the first
// paint; this module keeps it in step with the toggle in the navbar and tells the page when it changes.
import { createStore } from '../dom.js';

export const THEME_KEY = 'healthassist.theme';
const BAR_COLOURS = { light: '#ffffff', dark: '#0b1120' }; // the browser's address bar on phones (the same as --nav-bg)
const TRANSITION_MS = 250;

export function createTheme() {
  const root = document.documentElement;
  const media = typeof window.matchMedia === 'function' ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  let timer;

  const saved = () => {
    try {
      const v = localStorage.getItem(THEME_KEY);
      return v === 'light' || v === 'dark' ? v : null;
    } catch {
      return null; // storage can be blocked: the choice then lasts for this visit only
    }
  };
  const system = () => (media?.matches ? 'dark' : 'light');

  function apply(theme, animate) {
    if (animate) {
      root.classList.add('theme-changing'); // a short, soft colour change; never on first load
      clearTimeout(timer);
      timer = setTimeout(() => root.classList.remove('theme-changing'), TRANSITION_MS);
    }
    root.setAttribute('data-theme', theme);
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', BAR_COLOURS[theme]);
  }

  const current = root.getAttribute('data-theme');
  const initial = current === 'light' || current === 'dark' ? current : (saved() ?? system());
  apply(initial, false);
  const store = createStore(initial);

  const onSystemChange = () => {
    if (saved() !== null) return; // a choice made with the toggle beats the system
    const next = system();
    apply(next, true);
    store.set(next);
  };
  media?.addEventListener?.('change', onSystemChange);

  return {
    get: store.get,
    subscribe: store.subscribe,
    toggle() {
      const next = store.get() === 'dark' ? 'light' : 'dark';
      try {
        localStorage.setItem(THEME_KEY, next);
      } catch {
        /* not remembered: still works for this visit */
      }
      apply(next, true);
      store.set(next);
    },
    destroy() {
      clearTimeout(timer);
      media?.removeEventListener?.('change', onSystemChange);
    },
  };
}
