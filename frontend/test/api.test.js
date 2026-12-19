import { fixture, mockServer } from './helpers.js';
import { api, ApiError } from '../js/api.js';
const MESSAGE = 'a private symptom zebra-quartz-77';
describe('requests', () => {
  it('sends the message and position only in the body, never in the URL', async () => {
    const server = mockServer({ 'POST /api/assistant/message': () => ({ json: fixture('api_assistant_greeting') }), 'POST /api/hospitals/nearby': () => ({ json: fixture('nearby_hospitals') }) });
    await api.assistant({ message: MESSAGE });
    await api.nearby({ location: { lat: 12.9716, lon: 77.5946 }, kind: 'hospital', limit: 3, emergency: true, region: 'IN' });
    for (const c of server.calls) {
      expect(c.url).toBe(c.path);
      expect(c.url).not.toMatch(/[?#]/);
      expect(c.url).not.toContain('zebra');
      expect(c.url).not.toContain('12.97');
    }
    expect(server.calls[0]?.body).toEqual({ message: MESSAGE });
    expect(server.calls[1]?.body.location).toEqual({ lat: 12.9716, lon: 77.5946 });
  });
  it('asks for JSON, with no cookies, no caching and no referrer', async () => {
    const server = mockServer({ 'POST /api/assistant/message': () => ({ json: fixture('api_assistant_greeting') }) });
    await api.assistant({ message: 'hello' });
    const init = server.calls[0]?.init;
    expect(init).toMatchObject({ method: 'POST', credentials: 'omit', cache: 'no-store', referrerPolicy: 'no-referrer' });
    expect(init?.headers).toEqual({ 'Content-Type': 'application/json' });
  });
  it('sends cookies only on the account calls: the login cookie must travel there, and nowhere else', async () => {
    const server = mockServer({
      'POST /api/assistant/message': () => ({ json: fixture('api_assistant_greeting') }),
      'POST /api/auth/login': () => ({ json: { user: null } }),
      'POST /api/auth/register': () => ({ json: { user: null } }),
      'POST /api/auth/logout': () => ({ json: { ok: true } }),
    });
    await api.assistant({ message: 'hello' });
    await api.health();
    await api.me();
    await api.login({ email: 'a@example.com', password: 'x', remember: false });
    await api.register({ name: 'A', email: 'a@example.com', password: 'x', remember: false });
    await api.logout();
    const by = Object.fromEntries(server.calls.map((c) => [c.path, c.init.credentials]));
    expect(by).toEqual({
      '/api/assistant/message': 'omit',
      '/api/health': 'omit',
      '/api/auth/me': 'same-origin',
      '/api/auth/login': 'same-origin',
      '/api/auth/register': 'same-origin',
      '/api/auth/logout': 'same-origin',
    });
  });

  it('turns the account answers into kinds the forms can explain', async () => {
    const answer = (status, message) => () => ({ status, json: { error: { code: 'x', message } } });
    mockServer({ 'POST /api/auth/login': answer(401, 'No.'), 'POST /api/auth/register': answer(409, 'Taken.') });
    await expect(api.login({ email: 'a@example.com', password: 'x' })).rejects.toMatchObject({ kind: 'auth', status: 401, message: 'No.' });
    await expect(api.register({ name: 'A' })).rejects.toMatchObject({ kind: 'conflict', status: 409, message: 'Taken.' });
  });

  it('uses GET without a body for the health check', async () => {
    const server = mockServer();
    const health = await api.health();
    expect(health.ready).toBe(true);
    expect(server.calls[0]).toMatchObject({ method: 'GET', path: '/api/health' });
    expect(server.calls[0]?.init.body).toBeUndefined();
  });
});
describe('errors become ApiError with a kind the page can act on', () => {
  const call = () => api.assistant({ message: 'hello' });
  it('429 carries Retry-After', async () => {
    mockServer({ 'POST /api/assistant/message': () => ({ status: 429, headers: { 'Retry-After': '12' }, json: { error: { code: 'rate_limited', message: 'Too many requests.' } } }) });
    await expect(call()).rejects.toMatchObject({ kind: 'rate_limited', status: 429, retryAfter: 12 });
  });
  it('422 carries the field problems and not the submitted values', async () => {
    mockServer({ 'POST /api/assistant/message': () => ({ status: 422, json: { error: { code: 'invalid_request', message: 'The request is not valid.', fields: [{ field: 'message', message: 'String should have at least 1 character' }] } } }) });
    await expect(call()).rejects.toMatchObject({ kind: 'invalid', fields: [{ field: 'message' }] });
  });
  it('413 is too large', async () => {
    mockServer({ 'POST /api/assistant/message': () => ({ status: 413, json: { error: { code: 'payload_too_large', message: 'The request is too large.' } } }) });
    await expect(call()).rejects.toMatchObject({ kind: 'too_large' });
  });
  it.each([500, 502, 503])('%s is a server problem', async (status) => {
    mockServer({ 'POST /api/assistant/message': () => ({ status, json: { error: { code: 'internal_error', message: 'Something went wrong.' } } }) });
    await expect(call()).rejects.toMatchObject({ kind: 'server', status });
  });
  it('an error page that is not JSON is still a server problem', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('<html>Bad gateway</html>', { status: 502 })));
    await expect(call()).rejects.toMatchObject({ kind: 'server', status: 502 });
  });
  it('a 200 that is not JSON is not trusted', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('hello', { status: 200 })));
    await expect(call()).rejects.toMatchObject({ kind: 'server' });
  });
  it('a failed connection is "network"', async () => {
    mockServer({ 'POST /api/assistant/message': () => ({ networkError: true }) });
    const e = await call().catch((x) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect(e).toMatchObject({ kind: 'network' });
  });
  it('never puts the message into an error', async () => {
    mockServer({ 'POST /api/assistant/message': () => ({ networkError: true }) });
    const e = (await api.assistant({ message: MESSAGE }).catch((x) => x));
    expect(JSON.stringify({ m: e.message, f: e.fields })).not.toContain('zebra');
  });
});
describe('waiting', () => {
  it('gives up after the deadline', async () => {
    vi.useFakeTimers();
    mockServer({ 'POST /api/assistant/message': () => ({ hang: true }) });
    const pending = expect(api.assistant({ message: 'hello' })).rejects.toMatchObject({ kind: 'timeout' });
    await vi.advanceTimersByTimeAsync(130_001);
    await pending;
  });
  it('can be cancelled by the caller, and says it was cancelled (not timed out)', async () => {
    mockServer({ 'POST /api/assistant/message': () => ({ hang: true }) });
    const ctrl = new AbortController();
    const pending = expect(api.assistant({ message: 'hello' }, ctrl.signal)).rejects.toMatchObject({ kind: 'aborted' });
    await Promise.resolve();
    ctrl.abort();
    await pending;
  });
  it('does not even start when it was cancelled before', async () => {
    mockServer({ 'POST /api/assistant/message': () => ({ hang: true }) });
    const ctrl = new AbortController();
    ctrl.abort();
    await expect(api.assistant({ message: 'hello' }, ctrl.signal)).rejects.toMatchObject({ kind: 'aborted' });
  });
});
