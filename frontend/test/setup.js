import '@testing-library/jest-dom/vitest';
import { afterEach, vi } from 'vitest';
import { unmountAll } from './mounted.js';
afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  // each test sets up its own browser: no geolocation, a secure page, nothing remembered
  Reflect.deleteProperty(navigator, 'geolocation');
  Reflect.deleteProperty(window, 'isSecureContext');
  window.history.replaceState(null, '', '/'); // no ?debug=1 left over, no page address
  document.documentElement.removeAttribute('data-theme'); // each test starts with no theme set, like a first visit
  document.documentElement.classList.remove('theme-changing');
  try {
    localStorage.clear();
    sessionStorage.clear();
  }
  catch {
    /* not available in every environment */
  }
});
