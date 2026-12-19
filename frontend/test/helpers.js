// Test helpers: real server responses as fixtures, a fake server behind fetch, and a fake browser geolocation.
import { vi } from 'vitest';
import { createApp } from '../js/app.js';
import { mounted } from './mounted.js';
const files = import.meta.glob('./fixtures/*.json', { eager: true, import: 'default' });
/** A response the real server produced (recorded by scripts/tools/capture_integration_fixtures.py). Each call returns a fresh copy. */
export function fixture(name) {
  const found = files[`./fixtures/${name}.json`];
  if (found === undefined)
    throw new Error(`no fixture named ${name}`);
  return structuredClone(found);
}
/** Replaces fetch with a fake server. Routes look like "POST /api/assistant/message". /api/health answers "ready" unless overridden. */
export function mockServer(routes = {}) {
  const calls = [];
  const table = {
    'GET /api/health': () => ({ json: fixture('health') }),
    'GET /api/auth/me': () => ({ json: { user: null, providers: { google: false, github: false } } }), // nobody is logged in unless a test says so
    ...routes,
  };
  const fetchMock = vi.fn(async (input, init = {}) => {
    const url = String(input);
    const method = (init.method ?? 'GET').toUpperCase();
    const path = url.replace(/^https?:\/\/[^/]+/, '');
    const body = typeof init.body === 'string' ? JSON.parse(init.body) : undefined;
    calls.push({ method, url, path, body, init });
    const handler = table[`${method} ${path}`];
    const out = handler ? await handler(body, init) : { status: 404, json: { error: { code: 'not_found', message: 'no such route' } } };
    if (out.networkError)
      throw new TypeError('Failed to fetch');
    if (out.hang) {
      await new Promise((_, reject) => {
        const stop = () => reject(new DOMException('aborted', 'AbortError'));
        if (init.signal?.aborted)
          stop();
        else
          init.signal?.addEventListener('abort', stop, { once: true });
      });
    }
    return new Response(JSON.stringify(out.json ?? {}), { status: out.status ?? 200, headers: { 'Content-Type': 'application/json', ...out.headers } });
  });
  vi.stubGlobal('fetch', fetchMock);
  return {
    calls,
    fetchMock,
    to: (route) => calls.filter((c) => `${c.method} ${c.path}` === route),
  };
}
export const LANDMARK = { latitude: 12.97163, longitude: 77.59461, accuracy: 20 }; // a public landmark in Bengaluru
/** A fake navigator.geolocation. Returns the spy so tests can see how it was called. */
export function mockGeolocation(behavior = { position: LANDMARK }) {
  const getCurrentPosition = vi.fn((ok, fail, _options) => {
    if (behavior.hang)
      return;
    if (behavior.error) {
      fail?.({ code: behavior.error, message: 'test', PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3 });
      return;
    }
    const p = behavior.position ?? LANDMARK;
    ok({ coords: { latitude: p.latitude, longitude: p.longitude, accuracy: p.accuracy ?? 10 }, timestamp: Date.now() });
  });
  Object.defineProperty(navigator, 'geolocation', { value: { getCurrentPosition }, configurable: true });
  return getCurrentPosition;
}
export function removeGeolocation() {
  Reflect.deleteProperty(navigator, 'geolocation');
  Object.defineProperty(navigator, 'geolocation', { value: undefined, configurable: true });
}
export function setSecureContext(secure) {
  Object.defineProperty(window, 'isSecureContext', { value: secure, configurable: true });
}
export function setRegion(region) {
  localStorage.setItem('healthcare-assistant.region', region);
}

// ---------------------------------------------------------------- mounting the real site in the test page

/** Builds the whole site (header, page, footer) in the test page, exactly as js/main.js does. */
export function mountApp() {
  const container = document.createElement('div');
  document.body.append(container);
  const app = createApp(container);
  const handle = {
    container,
    unmount() {
      app.destroy();
      container.remove();
    },
  };
  mounted.push(handle);
  return handle;
}

/** Puts one component's element in the test page. */
export function mountElement(el) {
  const container = document.createElement('div');
  container.append(el);
  document.body.append(container);
  return { container };
}
