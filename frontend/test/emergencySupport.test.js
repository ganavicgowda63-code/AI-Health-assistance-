// Phase 11: the facility list copes with the fields an honest data source leaves empty.
import { screen } from '@testing-library/dom';
import { fixture, mountElement } from './helpers.js';
import { facilityList } from '../js/components/facilityList.js';

vi.mock('../js/components/nearbyMap.js', () => ({
  mountMap: async (box) => {
    box.setAttribute('data-testid', 'map');
    return () => box.removeAttribute('data-testid');
  },
}));

describe('a facility list fed by a source that leaves fields empty', () => {
  const real = fixture('nearby_hospitals');
  const base = real.facilities[0];
  const show = (facilities) => mountElement(facilityList({ facilities, title: 'Nearest hospitals', source: real.source, fallback: real.fallback }));

  it('copes with a null phone number: no Call button, no "null" or "undefined" on the page', () => {
    const { container } = show([{ ...base, phone: null, call_url: null, website: null, address: null }]);
    expect(screen.queryByRole('link', { name: /Call/ })).not.toBeInTheDocument();
    expect(container.textContent).not.toMatch(/null|undefined/);
    expect(screen.getByRole('link', { name: /Directions/ })).toBeInTheDocument();
  });

  it('copes with a missing phone key and a missing direction', () => {
    const { phone, direction, ...rest } = base; // eslint-disable-line no-unused-vars
    const { container } = show([rest]);
    expect(container.textContent).not.toMatch(/undefined|NaN/);
    expect(screen.queryByRole('link', { name: /Call/ })).not.toBeInTheDocument();
  });

  it('offers no map when no place has coordinates, and a map when at least one has', () => {
    show([{ ...base, lat: null, lon: null }]);
    expect(screen.queryByRole('button', { name: /Show on map/ })).not.toBeInTheDocument();
  });

  it('still offers the map when only some places lack coordinates', () => {
    show([base, { ...base, name: 'No position', lat: undefined, lon: undefined }]);
    expect(screen.getByRole('button', { name: /Show on map/ })).toBeInTheDocument();
  });

  it('never makes a Call link from an unusable tel value', () => {
    show([{ ...base, phone: '12', call_url: 'tel:12' }]);
    expect(screen.queryByRole('link', { name: /Call/ })).not.toBeInTheDocument();
  });
});
