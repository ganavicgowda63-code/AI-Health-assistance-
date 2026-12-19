import { fixture, mockGeolocation, mockServer } from './helpers.js';
import { findNearby, mapsNearMe, requestFromAction } from '../js/lib/nearbyFlow.js';
const base = { by: { type: 'device', highAccuracy: true, timeoutMs: 8000 }, kind: 'hospital', emergency: true, region: 'IN', limit: 3 };
const ok = () => ({ json: fixture('nearby_hospitals') });
describe('findNearby from the device position', () => {
  it('asks the browser, then the server, and reports both stages in order', async () => {
    const geo = mockGeolocation({ position: { latitude: 12.971634, longitude: 77.594612 } });
    const server = mockServer({ 'POST /api/hospitals/nearby': ok });
    const stages = [];
    const result = await findNearby({ ...base, onStage: (s) => stages.push(s) });
    expect(stages).toEqual(['asking', 'searching']);
    expect(geo.mock.calls[0]?.[2]).toMatchObject({ enableHighAccuracy: true, timeout: 8000 });
    expect(server.to('POST /api/hospitals/nearby')[0]?.body).toEqual({
      location: { lat: 12.9716, lon: 77.5946 },
      kind: 'hospital',
      limit: 3,
      emergency: true,
      region: 'IN',
    });
    expect(result).toMatchObject({ ok: true, kind: 'hospital', originLabel: 'You are here', origin: { lat: 12.9716, lon: 77.5946 } });
    expect(result.ok && result.facilities.length).toBeGreaterThan(0);
    expect(result.ok && result.source).toContain('OpenStreetMap');
  });
  it.each([
    [1, 'denied'],
    [2, 'unavailable'],
    [3, 'timeout'],
  ])('when the browser says %s the server is never asked, and a maps link is still offered', async (code, reason) => {
    mockGeolocation({ error: code });
    const server = mockServer({ 'POST /api/hospitals/nearby': ok });
    const result = await findNearby(base);
    expect(result).toMatchObject({ ok: false, reason, fallback: { maps_search: 'https://www.google.com/maps/search/hospitals%20near%20me' } });
    expect(server.to('POST /api/hospitals/nearby')).toHaveLength(0);
  });
  it('prefers the server\'s own maps link (it knows the area) over the generic one', async () => {
    mockGeolocation();
    mockServer({ 'POST /api/hospitals/nearby': () => ({ json: { ...fixture('nearby_hospitals'), ok: false, error: 'lookup_failed', facilities: [], fallback: { maps_search: 'https://maps.example/near' } } }) });
    expect(await findNearby(base)).toMatchObject({ ok: false, reason: 'lookup_failed', fallback: { maps_search: 'https://maps.example/near' } });
  });
  it('a link the chat reply already carried is used when the server has none', async () => {
    mockGeolocation({ error: 1 });
    const result = await findNearby({ ...base, fallback: { maps_search: 'https://maps.example/from-reply' } });
    expect(result).toMatchObject({ ok: false, fallback: { maps_search: 'https://maps.example/from-reply' } });
  });
});
describe('findNearby from a typed place', () => {
  it('sends the place, never touches the browser location, and starts the map at the place', async () => {
    const geo = mockGeolocation();
    const server = mockServer({ 'POST /api/hospitals/nearby': () => ({ json: fixture('nearby_pharmacy_place') }) });
    const result = await findNearby({ ...base, by: { type: 'place', place: 'Koramangala, Bengaluru' }, kind: 'pharmacy', emergency: false, limit: 5 });
    expect(geo).not.toHaveBeenCalled();
    expect(server.calls[0]?.body).toEqual({ place: 'Koramangala, Bengaluru', kind: 'pharmacy', limit: 5, emergency: false, region: 'IN' });
    expect(result).toMatchObject({ ok: true, kind: 'pharmacy', originLabel: 'Koramangala' });
    expect(result.ok && result.origin).toMatchObject({ lat: expect.any(Number), lon: expect.any(Number) });
  });
});
describe('findNearby failures from the server', () => {
  const run = async (route) => {
    mockGeolocation();
    mockServer({ 'POST /api/hospitals/nearby': route });
    return findNearby(base);
  };
  it('place not found', async () => {
    expect(await run(() => ({ json: { ...fixture('nearby_hospitals'), ok: false, error: 'place_not_found', facilities: [] } }))).toMatchObject({ ok: false, reason: 'place_not_found' });
  });
  it('a successful search that found nothing', async () => {
    expect(await run(() => ({ json: { ...fixture('nearby_hospitals'), facilities: [] } }))).toMatchObject({ ok: false, reason: 'none_found' });
  });
  it('rate limited, with how long to wait', async () => {
    expect(await run(() => ({ status: 429, headers: { 'Retry-After': '20' }, json: { error: { code: 'rate_limited', message: 'x' } } }))).toMatchObject({ ok: false, reason: 'rate_limited', retryAfter: 20 });
  });
  it('server unreachable', async () => {
    expect(await run(() => ({ networkError: true }))).toMatchObject({ ok: false, reason: 'network' });
  });
  it('server error', async () => {
    expect(await run(() => ({ status: 500, json: { error: { code: 'internal_error', message: 'x' } } }))).toMatchObject({ ok: false, reason: 'lookup_failed' });
  });
  it('cancelled while searching', async () => {
    mockGeolocation();
    mockServer({ 'POST /api/hospitals/nearby': () => ({ hang: true }) });
    const ctrl = new AbortController();
    const pending = findNearby({ ...base, signal: ctrl.signal, onStage: (s) => s === 'searching' && ctrl.abort() });
    expect(await pending).toMatchObject({ ok: false, reason: 'aborted' });
  });
});
describe('requestFromAction: what the server asked for', () => {
  it('an emergency: hospitals, emergency first, precise position, as long as the server said', () => {
    expect(requestFromAction({ type: 'request_location', reason: 'emergency', purpose: 'nearest_hospitals', high_accuracy: true, timeout_ms: 8000 })).toEqual({
      kind: 'hospital',
      emergency: true,
      highAccuracy: true,
      timeoutMs: 8000,
    });
  });
  it('a pharmacy question: that kind of place, no emergency ranking, a coarse position is enough', () => {
    expect(requestFromAction({ type: 'request_location', reason: 'user_request', purpose: 'nearby_pharmacy', high_accuracy: false, timeout_ms: 8000 })).toEqual({
      kind: 'pharmacy',
      emergency: false,
      highAccuracy: false,
      timeoutMs: 8000,
    });
  });
  it('every kind the server can name is understood, and anything else means hospitals', () => {
    for (const kind of ['hospital', 'clinic', 'pharmacy', 'dentist', 'laboratory', 'blood_bank']) {
      expect(requestFromAction({ type: 'request_location', purpose: `nearby_${kind}` }).kind).toBe(kind);
    }
    expect(requestFromAction({ type: 'request_location', purpose: 'nearby_casino' }).kind).toBe('hospital');
    expect(requestFromAction({ type: 'request_location' }).kind).toBe('hospital');
  });
  it('keeps the timeout within sane bounds', () => {
    expect(requestFromAction({ type: 'request_location', timeout_ms: 1 }).timeoutMs).toBe(2000);
    expect(requestFromAction({ type: 'request_location', timeout_ms: 10 ** 9 }).timeoutMs).toBe(30_000);
    expect(requestFromAction({ type: 'request_location' }).timeoutMs).toBe(8000);
  });
});
describe('mapsNearMe', () => {
  it('matches the link the server builds for the same question', () => {
    expect(mapsNearMe('hospital')).toBe('https://www.google.com/maps/search/hospitals%20near%20me');
    expect(mapsNearMe('pharmacy')).toBe('https://www.google.com/maps/search/pharmacies%20near%20me');
  });
});
