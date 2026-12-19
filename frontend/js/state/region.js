// The region decides which emergency numbers are shown. It is the one thing remembered in this browser (never the conversation).
import { REGIONS } from '../constants.js';
import { createStore } from '../dom.js';
import { guessRegion } from '../lib/emergency.js';

const KEY = 'healthcare-assistant.region';

function initial() {
  try {
    const stored = localStorage.getItem(KEY);
    const known = REGIONS.find((r) => r.code === stored);
    if (known) return known.code;
  } catch {
    /* storage can be blocked: fall through to the guess */
  }
  return guessRegion(typeof navigator === 'undefined' ? undefined : navigator.language);
}

export function createRegion() {
  const store = createStore(initial());
  return {
    get: store.get,
    subscribe: store.subscribe,
    set(next) {
      if (next === store.get()) return;
      store.set(next);
      try {
        localStorage.setItem(KEY, next);
      } catch {
        /* not remembered: still works for this visit */
      }
    },
  };
}
