// A tiny helper for building pages with the DOM. Everything that comes from outside (names, addresses, reply text) is added as
// text nodes or properties, never as HTML, so it cannot inject markup.

const PROPERTIES = new Set(['value', 'checked', 'disabled', 'open', 'hidden', 'selected']);

/**
 * h('a', { class: 'btn', href: '#/x', onclick: fn }, 'text', otherElement)
 * - on<event> keys add listeners; value/checked/disabled/open/hidden are set as properties
 * - aria-* keys are always written as strings ("true" / "false")
 * - false, null and undefined props and children are skipped; arrays are flattened
 */
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props ?? {})) {
    if (key.startsWith('aria-')) {
      if (value !== undefined && value !== null) el.setAttribute(key, String(value));
    } else if (value === undefined || value === null || value === false) {
      continue;
    } else if (key === 'class') {
      el.className = value;
    } else if (key.startsWith('on') && typeof value === 'function') {
      el.addEventListener(key.slice(2), value);
    } else if (PROPERTIES.has(key)) {
      el[key] = value;
    } else {
      el.setAttribute(key, value === true ? '' : String(value));
    }
  }
  append(el, children);
  return el;
}

export function append(parent, children) {
  for (const child of [children].flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    parent.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return parent;
}

/** Makes `parent`'s children exactly `desired`, touching only what changed (so focus and open <details> elsewhere survive). */
export function syncChildren(parent, desired) {
  desired.forEach((node, i) => {
    const current = parent.childNodes[i];
    if (current !== node) parent.insertBefore(node, current ?? null);
  });
  while (parent.childNodes.length > desired.length) parent.lastChild.remove();
}

/** A tiny observable value, used for the region, the server status and the conversation. */
export function createStore(initial) {
  let value = initial;
  const subscribers = new Set();
  return {
    get: () => value,
    set(next) {
      value = next;
      for (const fn of [...subscribers]) fn(value);
    },
    subscribe(fn) {
      subscribers.add(fn);
      return () => subscribers.delete(fn);
    },
  };
}
