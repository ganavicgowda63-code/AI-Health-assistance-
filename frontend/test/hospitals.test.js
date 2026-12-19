// Hospital discovery (Phase 8) and the hospital details page, against real recorded server answers.
import { screen, waitFor, within } from '@testing-library/dom';
import userEvent from '@testing-library/user-event';
import { fixture, mockGeolocation, mockServer, mountApp, setRegion } from './helpers.js';

const NEARBY = 'POST /api/hospitals/nearby';
const ID = 'osm-way-38750705';
const ok = (name) => () => ({ json: fixture(name) });

function open(route, routes = {}) {
  window.location.hash = `#/${route}`;
  setRegion('IN');
  const server = mockServer(routes);
  const user = userEvent.setup();
  const view = mountApp();
  return { server, user, ...view };
}
const byTyping = async (user, text = '560001') => {
  await user.click(await screen.findByRole('radio', { name: 'Type my location' }));
  await user.type(screen.getByLabelText('Your location'), text);
  await user.click(screen.getByRole('button', { name: 'Find hospitals' }));
};

describe('searching the hospital directory', () => {
  it('by a typed PIN code: sends the text, the radius and the limit in the body, and lists the hospitals nearest first', async () => {
    const { user, server } = open('hospitals', { [NEARBY]: ok('api_hospitals_nearby') });
    await byTyping(user);
    const results = await screen.findByRole('region', { name: 'Hospitals found' });
    expect(server.to(NEARBY)[0]?.body).toEqual({ location_text: '560001', radius_km: 10, limit: 10 });
    expect(server.to(NEARBY)[0]?.url).toBe('/api/hospitals/nearby');
    expect(within(results).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual(['Vydehi Superspeciality Hospital', expect.any(String), expect.any(String)]);
    expect(within(results).getByText(/Showing 3 of 266 within 5 km, nearest first \(straight-line distance\)/)).toBeInTheDocument();
  });
  it('each card shows the name, recorded type, address, distance, phone, specialties, emergency status and verification', async () => {
    const { user } = open('hospitals', { [NEARBY]: ok('api_hospitals_nearby') });
    await byTyping(user);
    const card = (await screen.findByRole('heading', { level: 3, name: 'Vydehi Superspeciality Hospital' })).closest('li');
    expect(within(card).getByText('Recorded type: Private')).toBeInTheDocument();
    expect(within(card).getByText(/No\.2 Vittal Mallya Road/)).toBeInTheDocument();
    expect(within(card).getByText('390 m')).toBeInTheDocument();
    expect(within(card).getByText(/straight-line distance/)).toBeInTheDocument();
    expect(within(card).getByText('+918022277979')).toBeInTheDocument();
    expect(within(card).getByRole('link', { name: /Call hospital/ })).toHaveAttribute('href', 'tel:+918022277979');
    expect(within(card).getByText(/Specialties recorded:/).parentElement).toHaveTextContent('multi speciality');
    expect(within(card).getByText('Emergency service not recorded')).toBeInTheDocument();
    expect(within(card).getByText('Unverified')).toBeInTheDocument();
    const directions = within(card).getByRole('link', { name: /Directions/ });
    expect(directions).toHaveAttribute('href', expect.stringContaining('https://www.google.com/maps/dir/'));
    expect(directions).toHaveAttribute('target', '_blank');
    expect(within(card).getByRole('link', { name: /Details/ })).toHaveAttribute('href', `#/hospital?id=${ID}`);
  });
  it('says every record is unverified and never calls a hospital open, operational, the best or the safest', async () => {
    const { user } = open('hospitals', { [NEARBY]: ok('api_hospitals_nearby') });
    await byTyping(user);
    await screen.findByRole('region', { name: 'Hospitals found' });
    expect(screen.getAllByText(/Every record is unverified/).length).toBeGreaterThan(0);
    expect(screen.getByText(/does not mean it is open, has space or can treat your problem/)).toBeInTheDocument();
    expect(screen.getByRole('main').textContent).not.toMatch(/open now|currently open|operational|best hospital|safest hospital|top[- ]rated|accepting patients/i);
  });
  it('with the browser location: asks only when the button is pressed, and sends the position in the body only', async () => {
    const geo = mockGeolocation();
    const { user, server } = open('hospitals', { [NEARBY]: ok('api_hospitals_nearby') });
    await screen.findByRole('button', { name: 'Find hospitals' });
    expect(geo).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Find hospitals' }));
    await screen.findByRole('region', { name: 'Hospitals found' });
    expect(geo).toHaveBeenCalledTimes(1);
    expect(server.to(NEARBY)[0]?.body).toEqual({ latitude: 12.9716, longitude: 77.5946, radius_km: 10, limit: 10 });
    expect(server.to(NEARBY)[0]?.url).not.toMatch(/12\.97|77\.59|[?#]/);
  });
  it('with a typed place: says nothing is asked of the person but words, sends the words, and names the place in the summary', async () => {
    const data = { ...fixture('api_hospitals_nearby'), location_name: 'Koramangala, Bengaluru, Bangalore Urban' };
    const { user, server } = open('hospitals', { [NEARBY]: () => ({ json: data }) });
    await user.click(await screen.findByRole('radio', { name: 'Type my location' }));
    expect(screen.queryByLabelText(/Latitude|Longitude/)).not.toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: /Latitude and longitude|PIN code/ })).not.toBeInTheDocument();
    await user.type(screen.getByLabelText('Your location'), '  Koramangala,   Bengaluru ');
    await user.click(screen.getByRole('button', { name: 'Find hospitals' }));
    const results = await screen.findByRole('region', { name: 'Hospitals found' });
    expect(server.to(NEARBY)[0]?.body).toEqual({ location_text: 'Koramangala, Bengaluru', radius_km: 10, limit: 10 });
    expect(server.to(NEARBY)[0]?.url).toBe('/api/hospitals/nearby');
    expect(within(results).getByText(/within 5 km of Koramangala, Bengaluru, Bangalore Urban, nearest first/)).toBeInTheDocument();
  });
  it('an empty or too short location is stopped before anything is sent', async () => {
    const { user, server } = open('hospitals', { [NEARBY]: ok('api_hospitals_nearby') });
    await user.click(await screen.findByRole('radio', { name: 'Type my location' }));
    await user.click(screen.getByRole('button', { name: 'Find hospitals' }));
    expect(await screen.findByText('Type an area, a city or a 6-digit PIN code.')).toBeInTheDocument();
    await user.type(screen.getByLabelText('Your location'), 'x');
    await user.click(screen.getByRole('button', { name: 'Find hospitals' }));
    expect(await screen.findByText('Type an area, a city or a 6-digit PIN code.')).toBeInTheDocument();
    expect(server.to(NEARBY)).toHaveLength(0);
  });
  it('a place the server cannot find, and a place service that is down, are explained in the server\'s words', async () => {
    const answers = [
      { status: 422, json: { success: false, error: { code: 'place_not_found', message: 'That place could not be found. Check the spelling, add the city, or type a 6-digit PIN code.' } } },
      { status: 503, json: { success: false, error: { code: 'place_search_unavailable', message: 'The place search could not be reached. Try again, or type a 6-digit PIN code, which works without it.' } } },
    ];
    const { user } = open('hospitals', { [NEARBY]: () => answers.shift() });
    await byTyping(user, 'Nowhereville');
    expect(await screen.findByText(/That place could not be found/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Find hospitals' }));
    expect(await screen.findByText(/The place search could not be reached/)).toBeInTheDocument();
  });
  it('sends the radius and the filters the person chose', async () => {
    const { user, server } = open('hospitals', { [NEARBY]: ok('api_hospitals_nearby') });
    await user.selectOptions(await screen.findByLabelText('Search radius'), '25');
    await user.selectOptions(screen.getByLabelText('Hospital type recorded in the source'), 'Government');
    await user.type(screen.getByLabelText('Specialty recorded in the source'), 'cardiology');
    await user.selectOptions(screen.getByLabelText('Emergency service'), 'yes_per_source');
    await user.selectOptions(screen.getByLabelText('How many to show'), '20');
    await byTyping(user);
    await screen.findByRole('region', { name: 'Hospitals found' });
    expect(server.to(NEARBY)[0]?.body).toEqual({ location_text: '560001', radius_km: 25, limit: 20, hospital_type: 'Government', specialty: 'cardiology', emergency_services: 'yes_per_source' });
  });
  it('a hospital with no phone number shows "No phone number recorded" and has no call link', async () => {
    const data = fixture('api_hospitals_nearby');
    Object.assign(data.hospitals[0], { phone: null, call_url: null });
    const { user } = open('hospitals', { [NEARBY]: () => ({ json: data }) });
    await byTyping(user);
    const card = (await screen.findByRole('heading', { level: 3, name: data.hospitals[0].name })).closest('li');
    expect(within(card).getByText('No phone number recorded')).toBeInTheDocument();
    expect(within(card).queryByRole('link', { name: /Call/ })).not.toBeInTheDocument();
  });
  it('a hospital with no coordinates is listed, but has no directions link, is not on the map, and says why', async () => {
    const data = fixture('api_hospitals_nearby');
    Object.assign(data.hospitals[1], { latitude: null, longitude: null, directions_url: null });
    const { user } = open('hospitals', { [NEARBY]: () => ({ json: data }) });
    await byTyping(user);
    const card = (await screen.findByRole('heading', { level: 3, name: data.hospitals[1].name })).closest('li');
    expect(within(card).getByText(/no usable position/)).toBeInTheDocument();
    expect(within(card).queryByRole('link', { name: /Directions/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Show on map/ })).toBeInTheDocument(); // the other two can still be mapped
  });
  it('with no usable coordinates at all there is no map button', async () => {
    const data = fixture('api_hospitals_nearby');
    for (const x of data.hospitals) Object.assign(x, { latitude: null, longitude: null, directions_url: null });
    const { user } = open('hospitals', { [NEARBY]: () => ({ json: data }) });
    await byTyping(user);
    await screen.findByRole('region', { name: 'Hospitals found' });
    expect(screen.queryByRole('button', { name: /Show on map/ })).not.toBeInTheDocument();
  });
  it('an empty result is explained, and does not say the area has no hospital', async () => {
    const { user } = open('hospitals', { [NEARBY]: ok('api_hospitals_nearby_empty') });
    await byTyping(user);
    expect(await screen.findByText(/No hospital recorded within 5 km/)).toBeInTheDocument();
    expect(screen.getByText(/does not mean there is no hospital nearby/)).toBeInTheDocument();
  });
  it('a possible duplicate is mentioned once on its card', async () => {
    const data = fixture('api_hospitals_nearby');
    data.hospitals[0].possible_duplicates = [{ hospital_id: 'x' }];
    const { user } = open('hospitals', { [NEARBY]: () => ({ json: data }) });
    await byTyping(user);
    expect(await screen.findByText(/Possibly listed more than once \(1 similar record\)/)).toBeInTheDocument();
  });
  it('a location that is blocked explains it and sends nothing', async () => {
    mockGeolocation({ error: 1 });
    const { user, server } = open('hospitals');
    await user.click(await screen.findByRole('button', { name: 'Find hospitals' }));
    expect(await screen.findByText(/Location access is blocked for this page/)).toBeInTheDocument();
    expect(server.to(NEARBY)).toHaveLength(0);
  });
});

describe('when the server answers with an error', () => {
  const cases = [
    ['422 uses the server message', { status: 422, json: { success: false, error: { code: 'invalid_pincode', message: 'pincode must be a 6-digit PIN code.' } } }, 'pincode must be a 6-digit PIN code.'],
    ['503 uses the server message', { status: 503, json: { success: false, error: { code: 'hospital_data_unavailable', message: 'The hospital data is not available right now. Please try again later.' } } }, /The hospital data is not available right now/],
    ['429 says how long to wait', { status: 429, headers: { 'Retry-After': '9' }, json: { error: { code: 'rate_limited', message: 'x' } } }, /Please wait 9 seconds/],
    ['500 is explained without technical detail', { status: 500, json: { error: { code: 'internal_error', message: 'Traceback secret path C:\\x' } } }, /could not be loaded/],
  ];
  it.each(cases)('%s', async (_name, response, expected) => {
    const { user } = open('hospitals', { [NEARBY]: () => response });
    await byTyping(user);
    const alert = await screen.findByRole('alert', {}, { timeout: 3000 });
    await waitFor(() => expect(within(screen.getByRole('main')).getAllByRole('alert').some((a) => (typeof expected === 'string' ? a.textContent.includes(expected) : expected.test(a.textContent)))).toBe(true));
    expect(alert.textContent).not.toMatch(/Traceback|C:\\/);
  });
  it('the server being unreachable is said plainly, with the emergency number', async () => {
    const { user } = open('hospitals', { [NEARBY]: () => ({ networkError: true }) });
    await byTyping(user);
    expect(await screen.findByText("Can't reach the server")).toBeInTheDocument();
    expect(screen.getAllByText(/call 112/).length).toBeGreaterThan(0);
  });
});

describe('hostile directory data is shown as text, never run', () => {
  it('names, addresses and links from the data cannot inject markup or javascript: links', async () => {
    const data = fixture('api_hospitals_nearby');
    Object.assign(data.hospitals[0], {
      name: '<img src=x onerror=alert(1)>Trap Hospital',
      address: '<script>alert(2)</script>',
      call_url: 'javascript:alert(3)',
      directions_url: 'javascript:alert(4)',
      source_url: 'javascript:alert(5)',
      phone: '<b>1</b>',
    });
    const { user, container } = open('hospitals', { [NEARBY]: () => ({ json: data }) });
    await byTyping(user);
    expect(await screen.findByText('<img src=x onerror=alert(1)>Trap Hospital')).toBeInTheDocument();
    expect(screen.getByRole('main').querySelector('img, script, b')).toBeNull();
    for (const a of container.querySelectorAll('a')) expect(a.getAttribute('href') ?? '').not.toMatch(/^\s*javascript:/i);
    const card = screen.getByText('<img src=x onerror=alert(1)>Trap Hospital').closest('li');
    expect(within(card).queryByRole('link', { name: /Call|Directions|Source/ })).not.toBeInTheDocument();
  });
});

describe('the hospital details page', () => {
  const detailRoutes = (over = {}) => ({
    [`GET /api/hospitals/${ID}`]: ok('api_hospital_detail'),
    ...over,
  });
  it('shows everything the record holds, with "Not recorded" for what is missing', async () => {
    open(`hospital?id=${ID}`, detailRoutes());
    expect(await screen.findByRole('heading', { level: 2, name: 'Vydehi Superspeciality Hospital' })).toBeInTheDocument();
    const main = screen.getByRole('main');
    expect(within(main).getByText('Private')).toBeInTheDocument();
    expect(within(main).getByText('Unverified')).toBeInTheDocument();
    expect(within(main).getByText('Not recorded', { selector: 'span' })).toBeInTheDocument(); // opening hours: the record has none
    expect(within(main).getByRole('link', { name: /Call hospital/ })).toHaveAttribute('href', 'tel:+918022277979');
    expect(within(main).getByRole('link', { name: /Directions/ })).toHaveAttribute('target', '_blank');
    expect(within(main).getByRole('link', { name: /vsshospital\.com/ })).toHaveAttribute('rel', expect.stringContaining('noopener'));
    expect(within(main).getByText(/ODbL 1\.0/)).toBeInTheDocument();
  });
  it('asks only for the hospital record: no availability, doctor or appointment request, and no booking control', async () => {
    const { server } = open(`hospital?id=${ID}`, detailRoutes());
    await screen.findByRole('heading', { level: 2, name: 'Vydehi Superspeciality Hospital' });
    expect(server.calls.filter((c) => c.path.startsWith('/api/hospitals/')).map((c) => c.path)).toEqual([`/api/hospitals/${ID}`]);
    const main = screen.getByRole('main');
    expect(within(main).queryByRole('heading', { name: /Service availability|Doctors|Appointments/ })).not.toBeInTheDocument();
    expect(within(main).queryByRole('button', { name: /book|reserve|confirm|schedule/i })).not.toBeInTheDocument();
    expect(main.textContent).not.toMatch(/Dr\.? [A-Z]|available today|slots? left/i);
  });
  it('says nothing here confirms that the hospital is open or can accept an emergency patient', async () => {
    open(`hospital?id=${ID}`, detailRoutes());
    expect(await screen.findByText('Call the hospital to confirm')).toBeInTheDocument();
    expect(screen.getByText(/Nothing on this page confirms that this hospital is open/)).toBeInTheDocument();
  });
  it('a hospital that does not exist is "not found", with a way back', async () => {
    open('hospital?id=nope', { 'GET /api/hospitals/nope': () => ({ status: 404, json: { success: false, error: { code: 'hospital_not_found', message: 'No hospital with this id.' } } }) });
    expect(await screen.findByText('No hospital with this id.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to the hospital search' })).toHaveAttribute('href', '#/hospitals');
  });
  it('without an id it says no hospital was chosen and asks for nothing from the server', async () => {
    const { server } = open('hospital', detailRoutes());
    expect(await screen.findByText('No hospital chosen')).toBeInTheDocument();
    expect(server.calls.filter((c) => c.path.startsWith('/api/hospitals'))).toHaveLength(0);
  });
});
