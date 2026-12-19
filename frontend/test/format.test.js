import { displayUrl, formatDistance, formatSeconds, safeHref, telHref } from '../js/lib/format.js';
describe('formatDistance', () => {
  it.each([
    [0.09, '90 m'],
    [0.8, '800 m'],
    [0.004, '10 m'],
    [0.995, '1.0 km'], // must not print "1000 m"
    [1, '1.0 km'],
    [1.26, '1.3 km'],
    [12.4, '12 km'],
  ])('%s km -> %s', (km, shown) => expect(formatDistance(km)).toBe(shown));
  it('prints nothing for impossible values', () => {
    expect(formatDistance(Number.NaN)).toBe('');
    expect(formatDistance(-1)).toBe('');
    expect(formatDistance(Number.POSITIVE_INFINITY)).toBe('');
  });
});
describe('safeHref: facility data comes from OpenStreetMap, which anyone can edit', () => {
  it.each(['https://example.org/a?b=1', 'http://example.org'])('lets %s through', (url) => {
    expect(safeHref(url)).toBe(new URL(url).href);
  });
  it.each([
    'javascript:alert(1)',
    'JaVaScRiPt:alert(1)',
    'java\nscript:alert(1)', // a newline inside the scheme is ignored by browsers
    'java\tscript:alert(1)',
    ' javascript:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    'vbscript:msgbox(1)',
    'file:///c:/windows/win.ini',
    'ftp://files.example.org',
    '//evil.example/x', // no scheme: relative
    '/relative/path',
    'https://', // no host
    'not a url',
    '',
  ])('refuses %j', (url) => expect(safeHref(url)).toBeUndefined());
  it('refuses missing values', () => {
    expect(safeHref(undefined)).toBeUndefined();
    expect(safeHref(null)).toBeUndefined();
  });
  it('can be told to allow other schemes, and only those', () => {
    expect(safeHref('tel:+918012345678', ['tel:'])).toBe('tel:+918012345678');
    expect(safeHref('https://example.org', ['tel:'])).toBeUndefined();
  });
});
describe('telHref', () => {
  it('accepts a tel: link made of digits', () => {
    expect(telHref('tel:+918012345678')).toBe('tel:+918012345678');
    expect(telHref('tel:112')).toBe('tel:112');
  });
  it.each(['tel:javascript:alert(1)', 'tel:12', 'tel:+91 80', 'tel:', 'https://example.org', 'javascript:1', '', undefined, null])('refuses %j', (v) => {
    expect(telHref(v)).toBeUndefined();
  });
});
describe('displayUrl', () => {
  it('shows host and path, decoded, without the scheme', () => {
    expect(displayUrl('https://www.google.com/maps/search/hospitals%20near%20me')).toBe('www.google.com/maps/search/hospitals near me');
    expect(displayUrl('https://example.org/')).toBe('example.org');
  });
  it('shortens long links', () => {
    const shown = displayUrl(`https://example.org/${'a'.repeat(200)}`);
    expect(shown.length).toBe(52);
    expect(shown.endsWith('…')).toBe(true);
  });
  it('does not throw on text that is not a link', () => {
    expect(displayUrl('nonsense')).toBe('nonsense');
  });
});
describe('formatSeconds', () => {
  it.each([
    [200, '<1 s'],
    [1340, '1.3 s'],
    [4904, '4.9 s'],
    [12_400, '12 s'],
  ])('%s ms -> %s', (ms, shown) => expect(formatSeconds(ms)).toBe(shown));
});
