import { mockGeolocation, removeGeolocation, setSecureContext } from './helpers.js';
import { GeoError, getPosition } from '../js/lib/geolocation.js';
describe('getPosition', () => {
  it('returns the position, rounded to about 11 m', async () => {
    mockGeolocation({ position: { latitude: 12.971634, longitude: 77.594612 } });
    expect(await getPosition()).toEqual({ lat: 12.9716, lon: 77.5946 });
  });
  it('passes the options to the browser', async () => {
    const spy = mockGeolocation();
    await getPosition({ highAccuracy: true, timeoutMs: 8000 });
    expect(spy.mock.calls[0]?.[2]).toEqual({ enableHighAccuracy: true, timeout: 8000, maximumAge: 60_000 });
    await getPosition();
    expect(spy.mock.calls[1]?.[2]).toEqual({ enableHighAccuracy: false, timeout: 8000, maximumAge: 60_000 });
  });
  it.each([
    [1, 'denied'],
    [2, 'unavailable'],
    [3, 'timeout'],
  ])('browser error %s becomes %s', async (code, reason) => {
    mockGeolocation({ error: code });
    await expect(getPosition()).rejects.toMatchObject({ name: 'GeoError', code: reason });
  });
  it('says so when the browser has no geolocation', async () => {
    removeGeolocation();
    await expect(getPosition()).rejects.toBeInstanceOf(GeoError);
    await expect(getPosition()).rejects.toMatchObject({ code: 'unsupported' });
  });
  it('does not even ask on a page that is not secure (the browser would refuse anyway)', async () => {
    const spy = mockGeolocation();
    setSecureContext(false);
    await expect(getPosition()).rejects.toMatchObject({ code: 'insecure' });
    expect(spy).not.toHaveBeenCalled();
  });
});
