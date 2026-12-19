import { h } from '../dom.js';
import { icon } from '../icons.js';

const snippet = (s) => (s.length > 70 ? `${s.slice(0, 69)}…` : s);

/**
 * The message box. onSend(text, { addToEarlier }) returns true when the message was accepted.
 * Call update({ busy, followUp, maxChars }) whenever those change.
 */
export function createComposer({ onSend, onStop }) {
  let busy = false;
  let followUp = null; // the earlier message the next one can be added to, when the assistant asked for more detail
  let maxChars = 2000;
  let addToEarlier = true;

  const textarea = h('textarea', {
    id: 'composer',
    rows: '1',
    'aria-label': 'Your message',
    'aria-describedby': 'composer-hint',
    'aria-invalid': 'false',
    oninput: () => {
      textarea.style.height = 'auto';
      textarea.style.height = `${Math.min(textarea.scrollHeight, 180)}px`;
      refresh();
    },
    onkeydown: (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        submit();
      }
    },
  });
  const hint = h('p', { id: 'composer-hint', class: 'hint', 'aria-live': 'polite' });
  const followHost = h('div');
  const row = h('div', { class: 'composer-row' }, textarea);
  const el = h(
    'form',
    {
      class: 'composer',
      onsubmit: (e) => {
        e.preventDefault();
        submit();
      },
    },
    followHost,
    row,
    hint,
  );
  let button = null;
  let buttonKind = '';

  function typed() {
    return textarea.value.trim();
  }
  function effective() {
    return addToEarlier && followUp ? followUp.length + 1 + typed().length : typed().length;
  }

  function submit() {
    const over = effective() - maxChars;
    if (busy || typed() === '' || over > 0) return;
    if (onSend(textarea.value, { addToEarlier: addToEarlier && followUp !== null })) {
      textarea.value = '';
      textarea.style.height = 'auto';
      refresh();
    }
  }

  function renderFollowUp() {
    if (!followUp) {
      followHost.replaceChildren();
      return;
    }
    const box = h('input', {
      type: 'checkbox',
      checked: addToEarlier,
      onchange: () => {
        addToEarlier = box.checked;
        refresh();
      },
    });
    followHost.replaceChildren(h('label', { class: 'followup' }, box, h('span', {}, 'Add this to my earlier message: ', h('q', {}, snippet(followUp)))));
  }

  function refresh() {
    const over = effective() - maxChars;
    const empty = typed() === '';
    textarea.setAttribute('aria-invalid', String(over > 0));
    textarea.placeholder = followUp ? 'Add the details here…' : 'Type your symptoms or question…';
    hint.className = over > 0 ? 'hint over' : 'hint';
    hint.textContent =
      over > 0
        ? `${over} character${over === 1 ? '' : 's'} too many. Please shorten your message.`
        : effective() > maxChars * 0.8
          ? `${maxChars - effective()} characters left`
          : 'Enter to send · Shift+Enter for a new line';

    const wanted = busy ? 'stop' : 'send';
    if (wanted !== buttonKind) {
      buttonKind = wanted;
      const next =
        wanted === 'stop'
          ? h('button', { type: 'button', class: 'btn danger-outline send', onclick: onStop }, icon('stop'), ' Stop')
          : h('button', { type: 'submit', class: 'btn primary send send-round' }, icon('send', 20), h('span', { class: 'sr-only' }, 'Send'));
      if (button) button.replaceWith(next);
      else row.append(next);
      button = next;
    }
    if (wanted === 'send') button.disabled = empty || over > 0;
  }

  renderFollowUp();
  refresh();

  return {
    el,
    textarea,
    update(next) {
      if (next.maxChars !== undefined) maxChars = next.maxChars;
      if (next.busy !== undefined) busy = next.busy;
      if (next.followUp !== undefined && next.followUp !== followUp) {
        followUp = next.followUp;
        addToEarlier = true; // each new request for more detail starts with "add to my earlier message" ticked
        renderFollowUp();
      }
      refresh();
    },
    focus: () => textarea.focus(),
  };
}
