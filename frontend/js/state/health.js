// Watches GET /api/health: is the server there, is it still loading its models, is the language model reachable.
//   state: { status: 'loading' } | { status: 'down' } | { status: 'warming' | 'degraded' | 'ok', health }
import { api, ApiError } from '../api.js';
import { createStore } from '../dom.js';

const WARMING_MS = 3_000;
const DOWN_MS = 5_000;
const OK_MS = 60_000;

export function createHealth() {
  const store = createStore({ status: 'loading' });
  let alive = true;
  let timer;
  let ctrl;

  const run = async () => {
    ctrl?.abort();
    ctrl = new AbortController();
    let wait = OK_MS;
    try {
      const health = await api.health(ctrl.signal);
      if (!alive) return;
      // a failed warm-up never becomes "ready": say so instead of showing "starting up" forever
      const status = health.ready ? (health.status === 'ok' ? 'ok' : 'degraded') : health.warmup_error ? 'degraded' : 'warming';
      store.set({ status, health });
      wait = status === 'warming' ? WARMING_MS : OK_MS;
    } catch (e) {
      if (!alive || (e instanceof ApiError && e.kind === 'aborted')) return;
      store.set({ status: 'down' });
      wait = DOWN_MS;
    }
    timer = setTimeout(() => void run(), wait);
  };

  void run();

  return {
    get: store.get,
    subscribe: store.subscribe,
    recheck() {
      clearTimeout(timer);
      void run();
    },
    destroy() {
      alive = false;
      clearTimeout(timer);
      ctrl?.abort();
    },
  };
}
