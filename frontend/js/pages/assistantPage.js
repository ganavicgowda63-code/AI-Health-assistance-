import { h, syncChildren } from '../dom.js';
import { chatLogo, icon } from '../icons.js';
import { createComposer } from '../components/composer.js';
import { statusBanner, welcome } from '../components/chrome.js';
import { createRegionPicker } from '../components/emergency.js';
import { renderMessage } from '../components/assistantMessage.js';
import { hrefFor } from '../router.js';

/** The chat page. ctx: { assistant, health, region, maxChars() }. Returns { el, destroy }. */
export function assistantPage({ assistant, health, region, maxChars }) {
  const picker = createRegionPicker({ region: region.get(), onRegion: region.set });
  const bannerHost = h('div');
  const threadEnd = h('div', { id: 'thread-end' });
  const thread = h('div', { class: 'thread', role: 'log', 'aria-label': 'Conversation', 'aria-live': 'polite' }, threadEnd);
  const composer = createComposer({ onSend: (text) => assistant.send(text), onStop: assistant.stop });

  const newChat = h(
    'button',
    {
      type: 'button',
      class: 'btn',
      onclick: () => {
        assistant.clear();
        composer.focus();
      },
    },
    icon('plus', 16),
    ' New chat',
  );

  const ctx = { region: region.get, onRetry: assistant.retry, finders: new Map() };
  const outside = h('p', { class: 'note outside-note', hidden: true });

  // ---- drawing: only what changed
  const rendered = new Map(); // message id -> { message, el }
  let lastKey = '';

  function renderThread(force = false) {
    const { messages, busy } = assistant.get();
    if (force) rendered.clear();
    if (messages.length === 0) ctx.finders.clear(); // "New chat"
    const nodes = [];
    if (messages.length === 0) nodes.push(welcome({ onPick: (t) => assistant.send(t), disabled: busy }));
    const seen = new Set();
    for (const m of messages) {
      let rec = rendered.get(m.id);
      if (!rec || rec.message !== m) {
        rec = { message: m, el: renderMessage(m, ctx) };
        rendered.set(m.id, rec);
      }
      seen.add(m.id);
      nodes.push(rec.el);
    }
    for (const id of [...rendered.keys()]) if (!seen.has(id)) rendered.delete(id);
    nodes.push(threadEnd);
    syncChildren(thread, nodes);
    newChat.disabled = messages.length === 0;

    // show the newest reply from its first line (an emergency's call button must not scroll away), a pending one from its end
    const last = messages[messages.length - 1];
    const key = last ? `${last.id}:${last.role === 'assistant' ? last.state : 'user'}` : '';
    if (last && key !== lastKey) {
      const el = document.getElementById(`msg-${last.id}`) ?? threadEnd;
      const calm = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      const done = last.role === 'assistant' && last.state === 'done';
      el.scrollIntoView?.({ block: done ? 'start' : 'end', behavior: calm ? 'auto' : 'smooth' });
    }
    lastKey = key;
  }

  function renderBanner() {
    const banner = statusBanner(health.get(), region.get());
    bannerHost.replaceChildren(...(banner ? [banner] : []));
    // when an outside service writes the answers, say so where the person types
    const writer = { gemini: 'Google Gemini', anthropic: 'Claude, from Anthropic' }[health.get().health?.components?.language_model?.provider];
    outside.hidden = !writer;
    outside.textContent = writer ? `Answers are written with ${writer}. Leave out names, phone numbers and other personal details.` : '';
  }
  function renderComposer() {
    composer.update({ busy: assistant.get().busy, followUp: null, maxChars: maxChars() });
  }

  const unsubscribe = [
    assistant.subscribe(() => {
      renderThread();
      renderComposer();
    }),
    health.subscribe(() => {
      renderBanner();
      renderComposer();
    }),
    region.subscribe(() => {
      picker.setRegion(region.get());
      renderBanner();
      renderThread(true); // fallback emergency numbers inside messages follow the region
    }),
  ];
  renderBanner();
  renderThread();
  renderComposer();

  const el = h(
    'div',
    {},
    bannerHost,
    h(
      'div',
      { class: 'page assistant-page' },
      h(
        'div',
        { class: 'page-head row' },
        h(
          'div',
          { class: 'title-row' },
          chatLogo(56),
          h('div', {}, h('h1', { id: 'page-title', tabindex: '-1' }, 'AI Health Assistant'), h('p', {}, 'Ask a health question or describe a symptom. Emergency warning signs are checked first, on every message.')),
        ),
        h('div', { class: 'page-tools' }, picker.el, newChat),
      ),
      h('section', { class: 'chat', 'aria-label': 'Chat' }, thread, composer.el),
      outside,
      h(
        'p',
        { class: 'page-note' },
        icon('shield', 16),
        ' General health information only: not medical advice and not a diagnosis. It cannot replace a doctor, and its emergency check can miss emergencies. If you feel very unwell or symptoms get worse, seek medical care. ',
        h('a', { href: hrefFor('privacy') }, 'What happens to what I type'),
      ),
    ),
  );

  return { el, destroy: () => unsubscribe.forEach((fn) => fn()) };
}
