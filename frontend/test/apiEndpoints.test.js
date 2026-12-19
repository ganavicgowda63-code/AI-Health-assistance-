// The central API service (js/api.js) against the routes the server really registers (Phases 7 to 11).
// The same list of paths is also checked against FastAPI's route table by backend/tests/test_frontend_integration.py.
import { fixture, mockServer } from './helpers.js';
import { api } from '../js/api.js';

const MESSAGE = 'a private symptom zebra-quartz-77';
const ok = (name) => () => ({ json: fixture(name) });

describe('every endpoint the pages use, with the server method, path and body', () => {
  it('sends each call to the registered route', async () => {
    const server = mockServer({
      'POST /api/assistant/message': ok('api_assistant_greeting'),
      'GET /api/emergency/contacts': ok('api_emergency_contacts'),
      'GET /api/emergency/assistance-status': () => ({ json: {} }),
      'POST /api/emergency/assistance': ok('api_emergency_assistance'),
      'POST /api/emergency/nearby-hospitals': ok('api_emergency_nearby'),
      'GET /api/ambulance/status': ok('api_ambulance_status'),
      'POST /api/hospitals/nearby': ok('api_hospitals_nearby'),
      'GET /api/hospitals/search?q=bowring&city=Bengaluru&limit=10': ok('api_hospitals_search'),
      'GET /api/hospitals/osm-way-1': ok('api_hospital_detail'),
    });
    await api.assistant({ message: 'hi', session_id: 's_1' });
    await api.emergencyContacts();
    await api.emergencyAssistanceStatus();
    await api.emergencyAssistance({ message: 'hi' });
    await api.emergencyNearbyHospitals({ latitude: 12.9, longitude: 77.5, radius_km: 10, limit: 5 });
    await api.ambulanceStatus();
    await api.hospitalsNearby({ latitude: 12.9, longitude: 77.5, radius_km: 10, limit: 10 });
    await api.hospitalsSearch({ q: 'bowring', city: 'Bengaluru', limit: 10, empty: '', nothing: undefined });
    await api.hospital('osm-way-1');
    expect(server.calls.map((c) => `${c.method} ${c.path}`)).toEqual([
      'POST /api/assistant/message',
      'GET /api/emergency/contacts',
      'GET /api/emergency/assistance-status',
      'POST /api/emergency/assistance',
      'POST /api/emergency/nearby-hospitals',
      'GET /api/ambulance/status',
      'POST /api/hospitals/nearby',
      'GET /api/hospitals/search?q=bowring&city=Bengaluru&limit=10',
      'GET /api/hospitals/osm-way-1',
    ]);
  });

  it('escapes an id so that it cannot change the path', async () => {
    const server = mockServer({});
    await api.hospital('a/b?c#d').catch(() => undefined);
    expect(server.calls[0]?.path).toBe('/api/hospitals/a%2Fb%3Fc%23d');
  });

  it('a position, a PIN code and a message only ever travel in a request body', async () => {
    const server = mockServer({
      'POST /api/hospitals/nearby': ok('api_hospitals_nearby'),
      'POST /api/emergency/nearby-hospitals': ok('api_emergency_nearby'),
      'POST /api/emergency/assistance': ok('api_emergency_assistance'),
    });
    await api.hospitalsNearby({ latitude: 12.34567, longitude: 77.65432, pincode: '560001', location_text: 'my private street zebra', radius_km: 5, limit: 3 });
    await api.emergencyNearbyHospitals({ latitude: 12.34567, longitude: 77.65432, radius_km: 5, limit: 3 });
    await api.emergencyAssistance({ message: MESSAGE });
    for (const c of server.calls) {
      expect(c.url).toBe(c.path);
      expect(c.url).not.toMatch(/[?#]|12\.34|77\.65|560001|zebra|street/);
    }
  });
});

describe('what the server says about a failure is kept for the pages that need it', () => {
  it('404 is "not_found" and carries the server code', async () => {
    mockServer({ 'GET /api/hospitals/nope': () => ({ status: 404, json: { success: false, error: { code: 'hospital_not_found', message: 'No hospital with this id.' } } }) });
    await expect(api.hospital('nope')).rejects.toMatchObject({ kind: 'not_found', status: 404, code: 'hospital_not_found', message: 'No hospital with this id.' });
  });
  it('422 carries the code and message of the Phase 8 error format', async () => {
    mockServer({ 'POST /api/hospitals/nearby': () => ({ status: 422, json: { success: false, error: { code: 'invalid_latitude', message: 'latitude must be between -90 and 90.' } } }) });
    await expect(api.hospitalsNearby({ latitude: 999, longitude: 0 })).rejects.toMatchObject({ kind: 'invalid', status: 422, code: 'invalid_latitude' });
  });
  it('a 503 from the assistant keeps its whole body, so a failed emergency check can be shown', async () => {
    const body = { success: false, status: 'emergency_check_unavailable', response: 'Your message was NOT checked.' };
    mockServer({ 'POST /api/assistant/message': () => ({ status: 503, json: body }) });
    const e = await api.assistant({ message: 'x' }).catch((x) => x);
    expect(e).toMatchObject({ kind: 'server', status: 503 });
    expect(e.payload).toEqual(body);
  });
  it('429 carries Retry-After on the hospital routes too', async () => {
    mockServer({ 'POST /api/hospitals/nearby': () => ({ status: 429, headers: { 'Retry-After': '9' }, json: { error: { code: 'rate_limited', message: 'Too many requests.' } } }) });
    await expect(api.hospitalsNearby({})).rejects.toMatchObject({ kind: 'rate_limited', retryAfter: 9 });
  });
});

describe('no other file knows the server addresses', () => {
  const sources = import.meta.glob('../js/**/*.js', { query: '?raw', import: 'default', eager: true });
  it('"/api/" appears only in js/api.js', () => {
    const offenders = Object.entries(sources)
      .filter(([path, text]) => !path.endsWith('/js/api.js') && /['"`]\/api\//.test(text))
      .map(([path]) => path);
    expect(offenders).toEqual([]);
  });
  it('no file holds a secret-looking key or fetches an absolute address of its own', () => {
    for (const [path, text] of Object.entries(sources)) {
      expect(text, path).not.toMatch(/AIza[0-9A-Za-z_-]{20,}|sk-ant-|ghp_[0-9A-Za-z]{20,}/);
      expect(text, path).not.toMatch(/fetch\(\s*['"`]https?:/);
    }
  });
});
