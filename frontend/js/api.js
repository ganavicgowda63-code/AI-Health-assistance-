const BASE = String(document.querySelector('meta[name="api-base"]')?.getAttribute('content') ?? '').replace(/\/+$/, '');
export class ApiError extends Error {
  kind;
  status;
  retryAfter;
  fields;
  code;
  payload;
  constructor(kind, message, extra = {}) {
    super(message);
    this.name = 'ApiError';
    this.kind = kind;
    this.status = extra.status ?? 0;
    this.retryAfter = extra.retryAfter;
    this.fields = extra.fields;
    this.code = extra.code; // the server's short error code, e.g. "invalid_latitude" (never shown as text: it is for the page's logic)
    this.payload = extra.payload; // the whole error body, kept for the few calls that must show it (an emergency check that failed)
  }
}
async function request(path, o) {
  if (o.signal?.aborted)
    throw new ApiError('aborted', 'The request was cancelled.'); // cancelled before it began: send nothing
  // one signal that fires on the caller's cancel OR on our own deadline, remembering which of the two it was
  const ctrl = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    ctrl.abort();
  }, o.timeoutMs);
  const onCancel = () => ctrl.abort();
  o.signal?.addEventListener('abort', onCancel, { once: true });
  try {
    let res;
    try {
      res = await fetch(BASE + path, {
        method: o.method,
        headers: o.body === undefined ? undefined : { 'Content-Type': 'application/json' },
        body: o.body === undefined ? undefined : JSON.stringify(o.body),
        signal: ctrl.signal,
        cache: 'no-store',
        credentials: o.credentials ?? 'omit', // no cookies, except on the account calls below: the login cookie must be stored and sent
        referrerPolicy: 'no-referrer',
      });
    }
    catch {
      if (o.signal?.aborted)
        throw new ApiError('aborted', 'The request was cancelled.');
      if (timedOut)
        throw new ApiError('timeout', 'The server took too long to answer.');
      throw new ApiError('network', 'The server could not be reached.');
    }
    let payload = null;
    try {
      payload = await res.json();
    }
    catch {
      /* an error page or an empty body: handled below */
    }
    if (res.ok) {
      if (payload === null || typeof payload !== 'object')
        throw new ApiError('server', 'The server sent an unreadable answer.', { status: res.status });
      return payload;
    }
    throw fromErrorResponse(res, payload);
  }
  finally {
    clearTimeout(timer);
    o.signal?.removeEventListener('abort', onCancel);
  }
}
function fromErrorResponse(res, payload) {
  const err = payload?.error;
  const message = typeof err?.message === 'string' ? err.message : '';
  const fields = Array.isArray(err?.fields) ? err.fields : undefined;
  const retryAfter = Number(res.headers.get('Retry-After')) || undefined;
  const code = typeof err?.code === 'string' ? err.code : undefined;
  const more = { code, payload };
  if (res.status === 404) return new ApiError('not_found', message || 'Not found.', { status: 404, ...more });
  if (res.status === 401) return new ApiError('auth', message || 'Please log in.', { status: 401 });
  if (res.status === 403) return new ApiError('forbidden', message || 'Not allowed.', { status: 403 });
  if (res.status === 409) return new ApiError('conflict', message || 'That already exists.', { status: 409 });
  if (res.status === 429)
    return new ApiError('rate_limited', message || 'Too many requests.', { status: 429, retryAfter, ...more });
  if (res.status === 413)
    return new ApiError('too_large', message || 'The request is too large.', { status: 413 });
  if (res.status === 422 || res.status === 400)
    return new ApiError('invalid', message || 'The request is not valid.', { status: res.status, fields, ...more });
  return new ApiError('server', message || 'The server had a problem.', { status: res.status, ...more });
}
// The one place that knows the server's addresses. Every page and every state module calls these functions: no other file contains
// an "/api/..." string (a test checks this), and each path below is checked against the routes the server really registers
// (backend/tests/test_frontend_integration.py). The server's address itself comes from <meta name="api-base"> in index.html.
const enc = encodeURIComponent;
/** "?a=1&b=2" from an object, skipping empty values. Only filters go here: a position or a message never travels in a URL. */
function query(params) {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== null && value !== '') q.set(key, String(value));
  }
  const s = q.toString();
  return s ? `?${s}` : '';
}
const get = (path, signal, timeoutMs = 15_000) => request(path, { method: 'GET', signal, timeoutMs });
const post = (path, body, signal, timeoutMs = 30_000) => request(path, { method: 'POST', body, signal, timeoutMs });

// An assistant answer can wait for the local model (up to 45 s queue + 60 s generation on the server), hence the long deadline.
export const api = {
  // ---- the assistant (Phase 7): the emergency engine reads the message first, on the server
  assistant: (body, signal) => post('/api/assistant/message', body, signal, 130_000),
  // ---- emergency (Phases 3 and 11)
  emergencyContacts: (signal) => get('/api/emergency/contacts', signal, 8_000),
  emergencyAssistanceStatus: (signal) => get('/api/emergency/assistance-status', signal, 8_000),
  emergencyAssistance: (body, signal) => post('/api/emergency/assistance', body, signal, 15_000),
  emergencyNearbyHospitals: (body, signal) => post('/api/emergency/nearby-hospitals', body, signal, 20_000),
  ambulanceStatus: (signal) => get('/api/ambulance/status', signal, 8_000),
  // ---- hospitals (Phase 8)
  hospitalsNearby: (body, signal) => post('/api/hospitals/nearby', body, signal, 20_000),
  hospitalsSearch: (params, signal) => get(`/api/hospitals/search${query(params)}`, signal, 20_000),
  hospital: (id, signal) => get(`/api/hospitals/${enc(id)}`, signal),
  // ---- the live map lookup (pharmacies, clinics, labs and so on), kept for the "other places" panel
  nearby: (body, signal) => post('/api/hospitals/nearby', body, signal, 40_000),
  // ---- accounts (optional) and the server's own status
  me: (signal) => request('/api/auth/me', { method: 'GET', signal, timeoutMs: 8_000, credentials: 'same-origin' }),
  login: (body, signal) => request('/api/auth/login', { method: 'POST', body, signal, timeoutMs: 20_000, credentials: 'same-origin' }),
  register: (body, signal) => request('/api/auth/register', { method: 'POST', body, signal, timeoutMs: 20_000, credentials: 'same-origin' }),
  logout: (signal) => request('/api/auth/logout', { method: 'POST', body: {}, signal, timeoutMs: 10_000, credentials: 'same-origin' }),
  health: (signal) => get('/api/health', signal, 6_000),
};
