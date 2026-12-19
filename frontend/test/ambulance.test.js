// Ambulance information (Phase 11): the ambulance number to call yourself, with its source and limit. Nothing else: the page never pretends
// to dispatch, book or track, and it no longer carries the status report, the provider list or the investigation notes.
import { screen, within } from '@testing-library/dom';
import userEvent from '@testing-library/user-event';
import { fixture, mockServer, mountApp, setRegion } from './helpers.js';

const STATUS = 'GET /api/ambulance/status';
const ok = (name) => () => ({ json: fixture(name) });

function open(routes = {}) {
  window.location.hash = '#/ambulance';
  setRegion('IN');
  const server = mockServer({ [STATUS]: ok('api_ambulance_status'), ...routes });
  const user = userEvent.setup();
  const view = mountApp();
  return { server, user, ...view };
}
const panel = async () => (await screen.findByText('For an ambulance, you must call')).closest('[role="alert"]');

describe('the ambulance page', () => {
  it('has the title, a one-line statement that nothing is connected, and the call panel', async () => {
    open();
    expect(await screen.findByRole('heading', { level: 1, name: 'Ambulance information' })).toBeInTheDocument();
    expect(screen.getByText('Information only. Ambulance dispatch, booking and tracking are not connected.')).toBeInTheDocument();
    await panel();
  });
  it('gives the ambulance number from the verified list as a call link, with its source, date and limit, and calls nothing by itself', async () => {
    open();
    const before = window.location.href;
    const box = await panel();
    expect(within(box).getByRole('link', { name: /Call 108/ })).toHaveAttribute('href', 'tel:108');
    expect(within(box).getByText(/Verified from official pages on 2026-11-19/)).toBeInTheDocument();
    expect(within(box).getByText(/108 is an ambulance number that exists in many states but not all/)).toBeInTheDocument();
    expect(within(box).getByText(/This site cannot send one/)).toBeInTheDocument();
    expect(within(box).getByText(/Taken from the verified emergency contact configuration/)).toBeInTheDocument();
    expect(window.location.href).toBe(before);
  });
  it('shows none of the removed content', async () => {
    open();
    await panel();
    const main = screen.getByRole('main');
    for (const heading of ['What this site can and cannot do', 'Ambulance providers', 'What was looked into', 'Next steps']) {
      expect(within(main).queryByRole('heading', { name: heading })).not.toBeInTheDocument();
      expect(within(main).queryByText(heading)).not.toBeInTheDocument();
    }
    for (const text of [
      /Dispatch connected/, /Booking supported/, /Tracking supported/, /Live integrations/,
      /This service cannot call, send, book or track an ambulance/,
      /No ambulance provider information is held/, /No verified ambulance provider information/, /Live ambulance dispatch is not connected/,
      /ERSS/, /State ambulance services/, /Private ambulance providers/, /Hospital ambulance services/, /Authorised manual directory import/,
      /Not implemented/, /Built, not a live connection/, /emergency page/i,
      /Ambulance (dispatch is not connected|booking is not supported|tracking is not supported)/,
      /cannot contact emergency services for you/, /depends on where you are/,
    ]) {
      expect(main.textContent, String(text)).not.toMatch(text);
    }
    expect(within(main).getAllByRole('link').every((a) => (a.getAttribute('href') ?? '').startsWith('tel:') || a.target === '_blank')).toBe(true); // call links and source links only
  });
  it('asks the server for the ambulance status only: no provider list', async () => {
    const { server } = open();
    await panel();
    expect(server.calls.filter((c) => c.path.startsWith('/api/ambulance')).map((c) => c.path)).toEqual(['/api/ambulance/status']);
  });
  it('has no button or link that books, dispatches, tracks or requests an ambulance', async () => {
    open();
    await panel();
    const main = screen.getByRole('main');
    expect(within(main).queryByRole('button')).not.toBeInTheDocument();
    for (const a of within(main).getAllByRole('link')) expect(a.textContent).not.toMatch(/book|dispatch|track|request|send an? ambulance|confirm/i);
    expect(main.textContent).not.toMatch(/ambulance (is|has been) (on the way|dispatched|booked|confirmed)|arriving in|eta\b/i);
  });
  it('keeps its navigation item, and the rest of the site is reachable from it', async () => {
    const { user } = open();
    await panel();
    const nav = screen.getByRole('navigation', { name: 'Main' });
    expect(within(nav).getByRole('link', { name: /Ambulance/ })).toHaveAttribute('aria-current', 'page');
    await user.click(within(nav).getByRole('link', { name: /Emergency/ }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Emergency assistance' })).toBeInTheDocument();
  });
  it('when the server cannot be reached: an explanation, and the page numbers for the region', async () => {
    open({ [STATUS]: () => ({ networkError: true }) });
    expect(await screen.findByText("Can't reach the server")).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: /Call 112/ }).length).toBeGreaterThan(0);
  });
});
