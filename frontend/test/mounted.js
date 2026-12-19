// Remembers what the tests put in the page so it can be taken out again. Its own file, and it imports nothing from the site: the
// setup file uses it, and the setup file runs before any test file can replace a module with vi.mock.
export const mounted = [];

export function unmountAll() {
  for (const m of mounted.splice(0)) m.unmount();
  document.body.replaceChildren();
}
