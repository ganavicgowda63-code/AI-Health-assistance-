// "Find places near here": get the device position (or take a typed place), ask the server, and return either facilities or a
// reason it did not work. Used by the chat (automatic, when the server asks for the location) and by the Find-care panel.
import { api, ApiError } from '../api.js';
import { FACILITY_KINDS } from '../constants.js';
import { GeoError, getPosition } from './geolocation.js';
/** A maps link that works with no position at all: the phone's maps app uses its own location. */
export function mapsNearMe(kind) {
  const term = FACILITY_KINDS.find((k) => k.code === kind)?.search ?? 'hospitals';
  return `https://www.google.com/maps/search/${encodeURIComponent(`${term} near me`)}`;
}
/** The search the server asked for in a `request_location` action: "nearest_hospitals" or "nearby_<kind>". */
export function requestFromAction(action) {
  const wanted = /^nearby_(.+)$/.exec(action.purpose ?? '')?.[1];
  const kind = FACILITY_KINDS.find((k) => k.code === wanted)?.code ?? 'hospital';
  const emergency = action.reason === 'emergency' || action.purpose === 'nearest_hospitals';
  return { kind, emergency, highAccuracy: action.high_accuracy ?? emergency, timeoutMs: clamp(action.timeout_ms ?? 8000, 2000, 30_000) };
}
const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
export async function findNearby(req) {
  const { kind } = req;
  const generic = req.fallback && Object.keys(req.fallback).length > 0 ? req.fallback : { maps_search: mapsNearMe(kind) };
  const fail = (reason, fallback = generic, retryAfter) => ({ ok: false, kind, reason, fallback, retryAfter });
  let body;
  let origin = null;
  if (req.by.type === 'device') {
    req.onStage?.('asking');
    try {
      origin = await getPosition({ highAccuracy: req.by.highAccuracy, timeoutMs: req.by.timeoutMs });
    }
    catch (e) {
      return fail(e instanceof GeoError ? e.code : 'unavailable');
    }
    body = { location: origin, kind, limit: req.limit, emergency: req.emergency, region: req.region };
  }
  else {
    body = { place: req.by.place, kind, limit: req.limit, emergency: req.emergency, region: req.region };
  }
  if (req.signal?.aborted)
    return fail('aborted');
  req.onStage?.('searching');
  try {
    const res = await api.nearby(body, req.signal);
    const fallback = Object.keys(res.fallback ?? {}).length > 0 ? res.fallback : generic;
    if (!res.ok)
      return fail(res.error === 'place_not_found' ? 'place_not_found' : 'lookup_failed', fallback);
    if (res.facilities.length === 0)
      return fail('none_found', fallback);
    const start = origin ?? (res.center ? { lat: res.center.lat, lon: res.center.lon } : null);
    const named = res.center?.name.split(',')[0]?.trim();
    return { ok: true, kind, facilities: res.facilities, source: res.source, fallback, origin: start, originLabel: origin ? 'You are here' : (named ?? 'Search area') };
  }
  catch (e) {
    if (!(e instanceof ApiError))
      return fail('lookup_failed');
    if (e.kind === 'aborted')
      return fail('aborted');
    if (e.kind === 'rate_limited')
      return fail('rate_limited', generic, e.retryAfter);
    return fail(e.kind === 'network' || e.kind === 'timeout' ? 'network' : 'lookup_failed');
  }
}
