// The conversation with the assistant (POST /api/assistant/message, the Phase 7 orchestrator).
//
// The server decides everything about safety: it runs its emergency engine on every message before anything else, and this file never
// looks at the text to decide whether something is an emergency. It only keeps what was said, the one request in flight, and the
// session id the server hands back so that it can keep the thread (the server keeps the session in memory; nothing is stored here
// or in the browser, and reloading the page starts a new conversation).
//
//   state: { messages, busy }
//   user message:      { id, role: 'user', text, at }
//   assistant message: { id, role: 'assistant', state: 'pending' | 'done' | 'error', outgoing, reply?, error?, at? }
//   reply: the server's answer exactly as it came, including the 503 body of a failed emergency check (a reply, not an error:
//          it says plainly that the message was NOT checked).
import { api, ApiError } from '../api.js';
import { createStore } from '../dom.js';
import { describeApiError } from '../lib/messages.js';

let counter = 0;
const nextId = () => `m${++counter}`;

/**
 * getRegion(): only used to word the error messages (the numbers to call when the server cannot be reached).
 * getMaxChars(): the longest message the page lets you send. onUnreachable(): lets the page re-check the server's health at once.
 */
export function createAssistant({ getRegion, getMaxChars, onUnreachable }) {
  const store = createStore({ messages: [], busy: false });
  let sessionId = null;
  let generation = 0; // bumped by "new chat": answers that arrive afterwards are dropped
  let ctrl = null;

  const change = (part) => store.set({ ...store.get(), ...part });
  const patch = (id, part) => change({ messages: store.get().messages.map((m) => (m.id === id && m.role === 'assistant' ? { ...m, ...part } : m)) });

  async function ask(id, outgoing) {
    const mine = generation;
    const own = new AbortController();
    ctrl = own;
    change({ busy: true });
    try {
      const body = sessionId ? { message: outgoing, session_id: sessionId } : { message: outgoing };
      const reply = await api.assistant(body, own.signal);
      if (mine !== generation) return;
      if (typeof reply.session_id === 'string') sessionId = reply.session_id;
      patch(id, { state: 'done', reply, error: undefined, at: Date.now() });
      // The server said this is an emergency. Ask its emergency-assistance endpoint for the numbers and the short instructions, so they
      // appear in the same reply. This only reacts to the server's flag; it is not a second opinion, and if it fails the reply already
      // shows the numbers it came with.
      if (reply.emergency_detected === true && reply.status === 'emergency') void addAssistance(id, outgoing, mine);
    } catch (e) {
      if (mine !== generation) return;
      // A failed emergency check arrives as a 503 whose body is the assistant's own reply ("NOT checked ... call 112"). Show that
      // reply, never a generic error, and never anything that reads like an all-clear.
      if (e instanceof ApiError && e.status === 503 && e.payload?.status === 'emergency_check_unavailable') {
        patch(id, { state: 'done', reply: e.payload, error: undefined, at: Date.now() });
      } else {
        const error = describeApiError(e, getRegion());
        patch(id, { state: 'error', error });
        if (error.kind === 'network' || error.kind === 'timeout') onUnreachable?.();
      }
    } finally {
      if (ctrl === own) {
        ctrl = null;
        change({ busy: false });
      }
    }
  }

  async function addAssistance(id, outgoing, mine) {
    try {
      const assistance = await api.emergencyAssistance({ message: outgoing });
      if (mine === generation && assistance?.success === true) patch(id, { assistance });
    } catch {
      /* the emergency reply is already on screen with its numbers */
    }
  }

  function send(text) {
    const typed = text.trim();
    if (!typed || store.get().busy || typed.length > getMaxChars()) return false;
    const id = nextId();
    change({
      messages: [...store.get().messages, { id: nextId(), role: 'user', text: typed, at: Date.now() }, { id, role: 'assistant', state: 'pending', outgoing: typed }],
    });
    void ask(id, typed);
    return true;
  }

  function retry(id) {
    const m = store.get().messages.find((x) => x.id === id);
    if (store.get().busy || !m || m.role !== 'assistant' || m.state !== 'error') return;
    patch(id, { state: 'pending', error: undefined });
    void ask(id, m.outgoing);
  }

  const stop = () => ctrl?.abort();

  function cancelAll() {
    generation += 1;
    ctrl?.abort();
    ctrl = null;
  }

  function clear() {
    cancelAll();
    sessionId = null;
    store.set({ messages: [], busy: false });
  }

  return { get: store.get, subscribe: store.subscribe, send, retry, stop, clear, destroy: cancelAll, hasSession: () => sessionId !== null };
}
