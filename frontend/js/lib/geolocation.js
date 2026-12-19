export class GeoError extends Error {
  code;
  constructor(code) {
    super(`geolocation: ${code}`);
    this.name = 'GeoError';
    this.code = code;
  }
}
const round4 = (n) => Math.round(n * 1e4) / 1e4; // about 11 m: the server needs no more than ~100 m
export function getPosition(opts = {}) {
  return new Promise((resolve, reject) => {
    if (typeof window !== 'undefined' && window.isSecureContext === false)
      return reject(new GeoError('insecure'));
    const geo = typeof navigator === 'undefined' ? undefined : navigator.geolocation;
    if (!geo)
      return reject(new GeoError('unsupported'));
    geo.getCurrentPosition((p) => resolve({ lat: round4(p.coords.latitude), lon: round4(p.coords.longitude) }), (e) => reject(new GeoError(e.code === 1 ? 'denied' : e.code === 3 ? 'timeout' : 'unavailable')), { enableHighAccuracy: opts.highAccuracy ?? false, timeout: opts.timeoutMs ?? 8000, maximumAge: opts.maximumAgeMs ?? 60_000 });
  });
}
