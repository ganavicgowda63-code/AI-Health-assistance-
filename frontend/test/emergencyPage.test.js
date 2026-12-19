// The Emergency page (Phases 3 and 11): verified numbers with sources, the server's check of a message, the optional nearest-hospital list
// and the ambulance status. The page reports; it never calls anyone, books, dispatches or tracks.
import { screen, waitFor, within } from '@testing-library/dom';
import userEvent from '@testing-library/user-event';
import { fixture, mockGeolocation, mockServer, mountApp, setRegion } from './helpers.js';

const CONTACTS = 'GET /api/emergency/contacts';
const AMBULANCE = 'GET /api/ambulance/status';
const PROVIDERS = 'GET /api/ambulance/providers';
const ASSIST = 'POST /api/emergency/assistance';
const NEARBY = 'POST /api/emergency/nearby-hospitals';
const ok = (name) => () => ({ json: fixture(name) });

const routes = (over = {}) => ({ [CONTACTS]: ok('api_emergency_contacts'), [AMBULANCE]: ok('api_ambulance_status'), [PROVIDERS]: ok('api_ambulance_providers'), ...over });

function open(over = {}, region = 'IN') {
  window.location.hash = '#/emergency';
  setRegion(region);
  const server = mockServer(routes(over));
  const user = userEvent.setup();
  const view = mountApp();
  return { server, user, ...view };
}
const panel = async () => (await screen.findByText('If anyone may be in danger, call now')).closest('[role="alert"]');

describe('the verified numbers', () => {
  it('shows tap-to-call buttons, built from the server list, first on the page', async () => {
    open();
    const box = await panel();
    expect(within(box).getByRole('link', { name: /Call 112/ })).toHaveAttribute('href', 'tel:112');
    expect(within(box).getByRole('link', { name: /Call 108/ })).toHaveAttribute('href', 'tel:108');
    const main = screen.getByRole('main');
    const firstSection = main.querySelector('.callout, section');
    expect(firstSection.contains(box) || firstSection === box).toBe(true); // before the forms and the hospital search
  });
  it('says you must call yourself, and that a button only opens the phone', async () => {
    open();
    const box = await panel();
    expect(within(box).getByText(/You must make the call yourself: a button only opens your phone/)).toBeInTheDocument();
  });
  it('lists each number with its official source, the date it was verified and its limits', async () => {
    open();
    const sources = await screen.findByRole('heading', { level: 2, name: 'Where these numbers come from' });
    const block = sources.closest('section');
    expect(within(block).getAllByText(/Verified from official pages on 2026-11-19/)).toHaveLength(2);
    const official = within(block).getAllByRole('link').filter((a) => /pib\.gov\.in|dial112\.mppolice\.gov\.in/.test(a.getAttribute('href')));
    expect(official.length).toBeGreaterThanOrEqual(3);
    expect(within(block).getByText(/The list was last checked on 2026-11-19/)).toBeInTheDocument();
    expect(within(block).getByText(/108 is an ambulance number that exists in many states but not all/)).toBeInTheDocument();
    expect(within(block).getByText(/do not work everywhere/)).toBeInTheDocument();
    expect(within(block).getByText(/Tapping a number only opens your phone's dialler/)).toBeInTheDocument();
  });
  it('uses the numbers built into the page, and says so, when the server cannot be reached', async () => {
    open({ [CONTACTS]: () => ({ networkError: true }) });
    const box = await panel();
    expect(within(box).getByRole('link', { name: /Call 112/ })).toHaveAttribute('href', 'tel:112');
    expect(within(box).getByText(/could not be reached, so these are the numbers built into this page/)).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Where these numbers come from' })).not.toBeInTheDocument(); // no sources are claimed for the built-in list
  });
  it('never calls by itself', async () => {
    open();
    const before = window.location.href;
    await panel();
    expect(window.location.href).toBe(before);
  });
});

describe('describe what is happening', () => {
  const fill = async (user, text) => {
    await user.type(await screen.findByLabelText('What is happening?'), text);
    await user.click(screen.getByRole('button', { name: 'Check this message' }));
  };
  it('shows what the server found, with the numbers and the short instructions', async () => {
    const { user, server } = open({ [ASSIST]: ok('api_emergency_assistance') });
    await fill(user, 'my father has chest pain');
    const title = await screen.findByText('Warning signs were found in your message');
    const box = title.closest('[role="alert"]');
    expect(within(box).getByRole('link', { name: /Call 112/ })).toHaveAttribute('href', 'tel:112');
    expect(within(box).getByText(/Tell the operator where you are/)).toBeInTheDocument();
    expect(server.to(ASSIST)[0]?.body).toEqual({ message: 'my father has chest pain' });
  });
  it('a message with no warning sign is never presented as an all-clear', async () => {
    const { user } = open({ [ASSIST]: ok('api_emergency_assistance_clear') });
    await fill(user, 'a recipe for lentil soup');
    const title = await screen.findByText('Result of the check');
    const box = title.closest('[role="alert"]');
    expect(within(box).getByText(/can miss emergencies/)).toBeInTheDocument();
    expect(within(box).getByRole('link', { name: /Call 112/ })).toBeInTheDocument();
    expect(box.textContent).not.toMatch(/you are safe|no emergency|nothing to worry|all clear\b(?!\.)|everything is fine/i);
    expect(screen.queryByText('Warning signs were found in your message')).not.toBeInTheDocument();
  });
  it('when the check cannot run: says the message was NOT checked and still gives the numbers', async () => {
    const body = { ...fixture('api_emergency_assistance'), status: 'emergency_check_unavailable', emergency_detected: false, message: 'The emergency check could not run, so your message was NOT checked. Call 112 now if this could be an emergency.' };
    const { user } = open({ [ASSIST]: () => ({ status: 503, json: body }) });
    await fill(user, 'chest pain');
    const title = await screen.findByText('Your message was NOT checked');
    const box = title.closest('[role="alert"]');
    expect(within(box).getByRole('link', { name: /Call 112/ })).toBeInTheDocument();
    expect(box.textContent).not.toMatch(/you are safe|no emergency/i);
  });
  it('asks for a description first rather than sending nothing', async () => {
    const { user, server } = open();
    await user.click(await screen.findByRole('button', { name: 'Check this message' }));
    expect(screen.getByText(/Describe what is happening first/)).toBeInTheDocument();
    expect(server.to(ASSIST)).toHaveLength(0);
  });
  it('another failure is explained without technical detail', async () => {
    const { user } = open({ [ASSIST]: () => ({ status: 500, json: { error: { message: 'Traceback secret' } } }) });
    await fill(user, 'chest pain');
    const alert = await screen.findByText('Not available right now');
    expect(alert.closest('[role="alert"]')).not.toHaveTextContent('Traceback');
  });
});

describe('nearest hospitals', () => {
  const search = async (user) => user.click(await screen.findByRole('button', { name: 'Find nearest hospitals' }));
  it('with a typed PIN code: sends only the typed text and radius, and shows the instructions, the hospitals and what is not confirmed', async () => {
    const { user, server } = open({ [NEARBY]: ok('api_emergency_nearby') });
    await user.click(await screen.findByRole('radio', { name: 'Type my location' }));
    await user.type(screen.getByLabelText('Your location'), '560001');
    await search(user);
    const results = await screen.findByRole('region', { name: 'Nearest hospitals' });
    expect(server.to(NEARBY)[0]?.body).toEqual({ location_text: '560001', radius_km: 10, limit: 5 });
    expect(within(results).getAllByRole('heading', { level: 3 })).toHaveLength(3);
    expect(screen.getByText('While you call')).toBeInTheDocument();
    expect(screen.getByText(/that any hospital is accepting emergency patients/)).toBeInTheDocument();
    expect(screen.getByText(/Not confirmed for any hospital here/)).toBeInTheDocument();
    expect(within(results).getAllByText('Unverified').length).toBe(3);
    expect(within(results).getAllByText(/straight-line distance/).length).toBeGreaterThan(0);
  });
  it('with the device location: asks the browser only when the button is pressed, and sends a position in the body', async () => {
    const geo = mockGeolocation();
    const { user, server } = open({ [NEARBY]: ok('api_emergency_nearby') });
    await screen.findByRole('button', { name: 'Find nearest hospitals' });
    expect(geo).not.toHaveBeenCalled(); // nothing is asked on page load
    await search(user);
    await screen.findByRole('region', { name: 'Nearest hospitals' });
    expect(geo).toHaveBeenCalledTimes(1);
    expect(server.to(NEARBY)[0]?.body).toEqual({ latitude: 12.9716, longitude: 77.5946, radius_km: 10, limit: 5 });
    expect(server.to(NEARBY)[0]?.url).toBe('/api/emergency/nearby-hospitals');
  });
  it('a blocked location says how to continue and sends nothing', async () => {
    mockGeolocation({ error: 1 });
    const { user, server } = open();
    await search(user);
    expect(await screen.findByText(/Location access is blocked for this page/)).toBeInTheDocument();
    expect(server.to(NEARBY)).toHaveLength(0);
  });
  it('a location that is too short is stopped before it is sent', async () => {
    const { user, server } = open();
    await user.click(await screen.findByRole('radio', { name: 'Type my location' }));
    await user.type(screen.getByLabelText('Your location'), '5');
    await search(user);
    expect(await screen.findByText('Type an area, a city or a 6-digit PIN code.')).toBeInTheDocument();
    expect(server.to(NEARBY)).toHaveLength(0);
  });
  it('a typed place is sent as words, and the place the server found is named', async () => {
    const data = { ...fixture('api_emergency_nearby'), location_name: 'Koramangala, Bengaluru' };
    const { user, server } = open({ [NEARBY]: () => ({ json: data }) });
    await user.click(await screen.findByRole('radio', { name: 'Type my location' }));
    await user.type(screen.getByLabelText('Your location'), 'Koramangala, Bengaluru');
    await search(user);
    const results = await screen.findByRole('region', { name: 'Nearest hospitals' });
    expect(server.to(NEARBY)[0]?.body).toEqual({ location_text: 'Koramangala, Bengaluru', radius_km: 10, limit: 5 });
    expect(within(results).getByText(/of Koramangala, Bengaluru, nearest first/)).toBeInTheDocument();
  });
  it('a hospital with no phone number and no position shows what is missing, with no call link and no map pin', async () => {
    const data = fixture('api_emergency_nearby');
    Object.assign(data.hospitals[0], { phone: null, call_url: null, latitude: null, longitude: null, directions_url: null });
    const { user } = open({ [NEARBY]: () => ({ json: data }) });
    await user.click(await screen.findByRole('radio', { name: 'Type my location' }));
    await user.type(screen.getByLabelText('Your location'), '560001');
    await search(user);
    const first = (await screen.findAllByRole('heading', { level: 3, name: 'Vydehi Superspeciality Hospital' }))[0].closest('li');
    expect(within(first).getByText('No phone number recorded')).toBeInTheDocument();
    expect(within(first).queryByRole('link', { name: /Call hospital/ })).not.toBeInTheDocument();
    expect(within(first).queryByRole('link', { name: /Directions/ })).not.toBeInTheDocument();
    expect(within(first).getByText(/no usable position/)).toBeInTheDocument();
  });
  it('an empty result says the directory may be incomplete and keeps the numbers on the page', async () => {
    const data = { ...fixture('api_emergency_nearby'), hospitals: [], returned: 0, total_results: 0 };
    const { user } = open({ [NEARBY]: () => ({ json: data }) });
    await user.click(await screen.findByRole('radio', { name: 'Type my location' }));
    await user.type(screen.getByLabelText('Your location'), '560001');
    await search(user);
    expect(await screen.findByText(/No hospital recorded within 10 km/)).toBeInTheDocument();
    expect(screen.getByText(/does not mean there is no hospital nearby/)).toBeInTheDocument();
    expect((await panel()).querySelector('a[href="tel:112"]')).not.toBeNull();
  });
  it('a failed lookup still leaves the call buttons next to the error', async () => {
    const { user } = open({ [NEARBY]: () => ({ status: 503, json: { success: false, error: { code: 'hospital_data_unavailable', message: 'The hospital list is not available right now. Call the emergency number.' } } }) });
    await user.click(await screen.findByRole('radio', { name: 'Type my location' }));
    await user.type(screen.getByLabelText('Your location'), '560001');
    await search(user);
    expect(await screen.findByText('The hospital list is not available right now. Call the emergency number.')).toBeInTheDocument();
    const results = screen.getByText('Nearest hospitals', { selector: 'h2' }).closest('section');
    expect(within(results).getAllByRole('link', { name: /Call 112/ }).length).toBeGreaterThan(0);
  });
});

describe('ambulance information on the emergency page', () => {
  it('only links to the ambulance page: none of the ambulance statements is repeated here', async () => {
    open();
    const section = (await screen.findByRole('heading', { level: 2, name: 'Ambulance information' })).closest('section');
    expect(within(section).getByRole('link', { name: /Ambulance information/ })).toHaveAttribute('href', '#/ambulance');
    expect(within(section).queryByRole('button')).not.toBeInTheDocument();
    const main = screen.getByRole('main').textContent;
    for (const line of [/cannot contact emergency services for you/, /Ambulance dispatch is not connected/, /Ambulance booking is not supported/, /Ambulance tracking is not supported/,
      /Which emergency numbers work depends on where you are/, /live status could not be loaded/, /Dispatch not connected/]) {
      expect(main, String(line)).not.toMatch(line);
    }
  });
  it('does not ask the server for the ambulance status at all', async () => {
    const { server } = open();
    await screen.findByRole('heading', { level: 2, name: 'Ambulance information' });
    expect(server.to(AMBULANCE)).toHaveLength(0);
  });
});

describe('the page does not decide', () => {
  it('has no frontend emergency rules: no keyword list, no classification', () => {
    // the only source of a verdict on this page is a server answer: this guards the page's code, not its look
    const files = import.meta.glob('../js/**/*.js', { query: '?raw', import: 'default', eager: true });
    const code = (text) => text.split('\n').filter((line) => !/placeholder:/.test(line)).join('\n').replace(/\/\/.*$/gm, ''); // an example in a text box is not a rule
    const suspicious = Object.entries(files).filter(([, text]) => /chest pain|can'?t breathe|cannot breathe|heart attack|unconscious|overdose|suicid/i.test(code(text)));
    expect(suspicious.map(([path]) => path)).toEqual([]);
  });
  it('waits for the server before saying anything about a message', async () => {
    const user = userEvent.setup();
    window.location.hash = '#/emergency';
    setRegion('IN');
    mockServer(routes({ [ASSIST]: () => ({ hang: true }) }));
    mountApp();
    await user.type(await screen.findByLabelText('What is happening?'), 'chest pain');
    await user.click(screen.getByRole('button', { name: 'Check this message' }));
    expect(await screen.findByText('Checking…')).toBeInTheDocument();
    expect(screen.queryByText('Warning signs were found in your message')).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Check this message' })).toBeDisabled());
  });
});
