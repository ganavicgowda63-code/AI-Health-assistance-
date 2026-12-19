// The light and dark theme: the toggle in the navbar, the saved choice, the system setting on a first visit, and the script that sets the theme
// before the first paint. Colours themselves are checked by `npm run contrast` and by the browser test.
import { screen, waitFor, within } from '@testing-library/dom';
import userEvent from '@testing-library/user-event';
import initScript from '../js/theme-init.js?raw';
import { mockServer, mountApp, setRegion } from './helpers.js';

const KEY = 'healthassist.theme';
const root = document.documentElement;

/** A fake window.matchMedia for the system colour setting. Returns { set(dark), listeners }. */
function fakeSystem(dark) {
  const listeners = new Set();
  const query = {
    get matches() {
      return state.dark;
    },
    addEventListener: (_type, fn) => listeners.add(fn),
    removeEventListener: (_type, fn) => listeners.delete(fn),
  };
  const state = { dark };
  Object.defineProperty(window, 'matchMedia', { value: () => query, configurable: true, writable: true });
  return {
    listeners,
    set(next) {
      state.dark = next;
      listeners.forEach((fn) => fn({ matches: next }));
    },
  };
}

afterEach(() => {
  Reflect.deleteProperty(window, 'matchMedia');
  document.querySelector('meta[name="theme-color"]')?.remove();
});

function open(route = '', { saved, system } = {}) {
  window.location.hash = route ? `#/${route}` : '';
  setRegion('IN');
  if (saved) localStorage.setItem(KEY, saved);
  const sys = system === undefined ? null : fakeSystem(system);
  mockServer();
  const user = userEvent.setup();
  const view = mountApp();
  return { user, sys, ...view };
}
const toggle = () => within(screen.getByRole('banner')).getByRole('button', { name: /Switch to (light|dark) mode/ });
const theme = () => root.getAttribute('data-theme');

describe('the toggle', () => {
  it('is a button in the navbar that shows a sun in light mode, and says what it will do', () => {
    open('', { system: false });
    expect(theme()).toBe('light');
    expect(toggle()).toHaveAttribute('aria-label', 'Switch to dark mode');
    expect(toggle()).toHaveAttribute('title', 'Switch to dark mode');
    expect(toggle().querySelector('svg')).not.toBeNull();
    expect(toggle().innerHTML).toContain('<circle cx="12" cy="12" r="4"'); // the sun
  });
  it('switches at once, shows a moon in dark mode, and switches back', async () => {
    const { user } = open('', { system: false });
    await user.click(toggle());
    expect(theme()).toBe('dark');
    expect(toggle()).toHaveAttribute('aria-label', 'Switch to light mode');
    expect(toggle().innerHTML).toContain('M21 12.8A9 9 0 1 1 11.2 3'); // the moon
    await user.click(toggle());
    expect(theme()).toBe('light');
    expect(toggle()).toHaveAttribute('aria-label', 'Switch to dark mode');
  });
  it('can be used with the keyboard', async () => {
    const { user } = open('', { system: false });
    toggle().focus();
    await user.keyboard('{Enter}');
    expect(theme()).toBe('dark');
    await user.keyboard(' ');
    expect(theme()).toBe('light');
  });
  it('is on every page, including the login and sign up pages', () => {
    for (const route of ['', 'assistant', 'emergency', 'hospitals', 'ambulance', 'about', 'help', 'privacy', 'terms', 'disclaimer', 'login', 'signup']) {
      const { unmount } = open(route, { system: false });
      expect(toggle(), route).toBeInTheDocument();
      unmount();
    }
  });
  it('updates the colour of the browser bar on phones', async () => {
    document.head.append(Object.assign(document.createElement('meta'), { name: 'theme-color', content: '#ffffff' }));
    const { user } = open('', { system: false });
    await user.click(toggle());
    expect(document.querySelector('meta[name="theme-color"]').content).toBe('#0b1120');
    await user.click(toggle());
    expect(document.querySelector('meta[name="theme-color"]').content).toBe('#ffffff');
  });
  it('adds a short colour transition while it changes, and removes it again (never on first load)', async () => {
    const { user } = open('', { system: false });
    expect(root.classList.contains('theme-changing')).toBe(false);
    await user.click(toggle());
    expect(root.classList.contains('theme-changing')).toBe(true);
    await waitFor(() => expect(root.classList.contains('theme-changing')).toBe(false), { timeout: 1000 });
  });
});

describe('the saved choice', () => {
  it('is written to localStorage when the toggle is used', async () => {
    const { user } = open('', { system: false });
    await user.click(toggle());
    expect(localStorage.getItem(KEY)).toBe('dark');
    await user.click(toggle());
    expect(localStorage.getItem(KEY)).toBe('light');
  });
  it('is restored after a refresh, even when the system says the opposite', () => {
    open('', { saved: 'dark', system: false });
    expect(theme()).toBe('dark');
    expect(toggle()).toHaveAttribute('aria-label', 'Switch to light mode');
  });
  it('survives moving between pages', async () => {
    const { user } = open('', { system: false });
    await user.click(toggle());
    for (const route of ['assistant', 'emergency', 'hospitals', 'login']) {
      window.location.hash = `#/${route}`;
      await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toBeInTheDocument());
      expect(theme(), route).toBe('dark');
      expect(toggle(), route).toHaveAttribute('aria-label', 'Switch to light mode');
    }
  });
  it('still works for this visit when storage is blocked', async () => {
    const { user } = open('', { system: false });
    const blocked = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    await user.click(toggle());
    expect(theme()).toBe('dark');
    blocked.mockRestore();
  });
  it('ignores a value in storage that is not a theme', () => {
    open('', { saved: 'purple', system: true });
    expect(theme()).toBe('dark'); // the system decides
  });
});

describe('the first visit', () => {
  it('follows a dark system setting', () => {
    open('', { system: true });
    expect(theme()).toBe('dark');
    expect(localStorage.getItem(KEY)).toBeNull(); // not saved until the person chooses
  });
  it('follows a light system setting', () => {
    open('', { system: false });
    expect(theme()).toBe('light');
  });
  it('is light when the browser cannot report a system setting', () => {
    open('');
    expect(theme()).toBe('light');
  });
  it('keeps following the system while nothing is saved', () => {
    const { sys } = open('', { system: false });
    sys.set(true);
    expect(theme()).toBe('dark');
    expect(toggle()).toHaveAttribute('aria-label', 'Switch to light mode');
  });
  it('stops following the system once a choice is saved', async () => {
    const { user, sys } = open('', { system: false });
    await user.click(toggle()); // dark, saved
    sys.set(false);
    sys.set(true);
    sys.set(false);
    expect(theme()).toBe('dark');
  });
  it('stops listening to the system when the site is taken down', () => {
    const { sys, unmount } = open('', { system: false });
    expect(sys.listeners.size).toBe(1);
    unmount();
    expect(sys.listeners.size).toBe(0);
  });
});

describe('the script that runs before the first paint (js/theme-init.js)', () => {
  const run = () => {
    root.removeAttribute('data-theme');
    new Function(initScript)(); // the file is a plain script: running its text is exactly what the browser does
    return theme();
  };
  it('uses the saved choice first', () => {
    fakeSystem(false);
    localStorage.setItem(KEY, 'dark');
    expect(run()).toBe('dark');
    fakeSystem(true);
    localStorage.setItem(KEY, 'light');
    expect(run()).toBe('light');
  });
  it('uses the system setting when nothing is saved, and light when there is none', () => {
    fakeSystem(true);
    expect(run()).toBe('dark');
    fakeSystem(false);
    expect(run()).toBe('light');
    Reflect.deleteProperty(window, 'matchMedia');
    expect(run()).toBe('light');
  });
  it('survives blocked storage and a junk value', () => {
    fakeSystem(true);
    localStorage.setItem(KEY, 'sepia');
    expect(run()).toBe('dark');
    const blocked = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    expect(run()).toBe('dark');
    blocked.mockRestore();
  });
  it('sets the colour of the browser bar too', () => {
    document.head.append(Object.assign(document.createElement('meta'), { name: 'theme-color', content: '#ffffff' }));
    fakeSystem(true);
    run();
    expect(document.querySelector('meta[name="theme-color"]').content).toBe('#0b1120');
  });
  it('is a plain script: no import, no export, no inline-style or network use', () => {
    expect(initScript).not.toMatch(/^\s*(import|export)\b/m);
    expect(initScript).not.toMatch(/fetch\(|XMLHttpRequest|innerHTML|eval\(/);
  });
});
