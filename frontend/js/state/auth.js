// Who is logged in. Accounts are optional: nothing on the site waits for this, and emergency help never depends on it.
//   state: { status: 'loading' | 'ready', user: null | { id, name, email, provider } }
import { api } from '../api.js';
import { createStore } from '../dom.js';

export function createAuth() {
  const store = createStore({ status: 'loading', user: null });
  let alive = true;
  const set = (part) => alive && store.set({ ...store.get(), ...part });

  async function refresh() {
    try {
      const me = await api.me();
      set({ status: 'ready', user: me.user ?? null });
    } catch {
      set({ status: 'ready' }); // the server is not answering: carry on as a visitor; the status banner says so
    }
  }
  void refresh();

  return {
    get: store.get,
    subscribe: store.subscribe,
    refresh,
    /** Throws an ApiError (kind 'auth', 'conflict', 'invalid', 'rate_limited', 'network', ...) the form can explain. */
    async login({ email, password, remember }) {
      const { user } = await api.login({ email, password, remember });
      set({ user });
    },
    async register({ name, email, password }) {
      const { user } = await api.register({ name, email, password, remember: false });
      set({ user });
    },
    async logout() {
      try {
        await api.logout();
      } finally {
        set({ user: null }); // whatever the server said, this page no longer shows a login
      }
    },
    destroy() {
      alive = false;
    },
  };
}
