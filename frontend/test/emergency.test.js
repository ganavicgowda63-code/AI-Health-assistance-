import { EMERGENCY_NUMBERS as numbers } from '../js/data/emergencyNumbers.js';
import { REGIONS } from '../js/constants.js';
import { emergencyEntries, emergencyText, guessRegion } from '../js/lib/emergency.js';
describe('emergency numbers', () => {
  it('has an entry for every region the page offers', () => {
    for (const r of REGIONS)
      expect(Object.keys(numbers)).toContain(r.code);
  });
  it('turns each number into its own tap-to-call entry', () => {
    expect(emergencyEntries('IN')).toEqual([
      { number: '112', label: 'national emergency' },
      { number: '108', label: 'ambulance' },
    ]);
    expect(emergencyEntries('US')).toEqual([{ number: '911', label: '' }]);
    expect(emergencyEntries('GB').map((e) => e.number)).toEqual(['999', '112']);
    expect(emergencyEntries('AU')).toEqual([{ number: '000', label: '' }]);
    expect(emergencyEntries('ANY').map((e) => e.number)).toEqual(['112', '911', '999', '000']);
    expect(emergencyEntries('ANY').map((e) => e.label)).toEqual(['India/EU', 'US/Canada', 'UK', 'Australia']);
  });
  it('every region yields at least one number', () => {
    for (const r of REGIONS)
      expect(emergencyEntries(r.code).length).toBeGreaterThan(0);
  });
  it('reads like the server text', () => {
    expect(emergencyText('IN')).toBe('112 (national emergency) or 108 (ambulance)');
  });
});
describe('guessRegion', () => {
  it.each([
    ['en-IN', 'IN'],
    ['en-US', 'US'],
    ['en-GB', 'GB'],
    ['en-AU', 'AU'],
    ['fr-CA', 'CA'],
    ['fr-FR', 'EU'],
    ['de-DE', 'EU'],
    ['es-ES', 'EU'],
    ['en_IN', 'IN'],
    ['en', 'ANY'],
    ['ja-JP', 'ANY'],
    ['', 'ANY'],
    [undefined, 'ANY'],
  ])('%s -> %s', (language, region) => expect(guessRegion(language)).toBe(region));
});
