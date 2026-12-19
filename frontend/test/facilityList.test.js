import { screen, within } from '@testing-library/dom';
import userEvent from '@testing-library/user-event';
import { fixture, mountElement } from './helpers.js';
import { facilityList } from '../js/components/facilityList.js';
// Leaflet needs a real browser: here the map is a stand-in, and what is tested is WHEN it is offered
vi.mock('../js/components/nearbyMap.js', () => ({
  mountMap: async (box) => {
    box.setAttribute('data-testid', 'map');
    return () => box.removeAttribute('data-testid');
  },
}));
const real = fixture('nearby_hospitals');
const one = (over) => ({ ...real.facilities[0], ...over });
const show = (facilities, source = real.source) => mountElement(facilityList({ facilities, title: 'Nearest hospitals', source, fallback: real.fallback }));
describe('a facility card', () => {
  it('shows the distance, the direction, the address and what the data says about opening and emergency care', () => {
    show([one({ name: 'City General', distance_km: 0.5, direction: 'NE', address: 'MG Road', open_24_7: true, emergency_department: true, rating: 4.1, rating_count: 230 })]);
    expect(screen.getByRole('heading', { level: 4, name: 'City General' })).toBeInTheDocument();
    expect(screen.getByText('500 m')).toBeInTheDocument();
    expect(screen.getByText('NE of you')).toBeInTheDocument();
    expect(screen.getByText('MG Road')).toBeInTheDocument();
    expect(screen.getByText('Open 24 hours')).toBeInTheDocument();
    expect(screen.getByText('Emergency department')).toBeInTheDocument();
    expect(screen.getByText('4.1 (230)')).toBeInTheDocument();
  });
  it.each([
    [{ open_24_7: false, open_now: true }, 'Open now'],
    [{ open_24_7: false, open_now: false }, 'Closed now'],
    [{ emergency_department: false }, 'No emergency department listed'],
  ])('%j shows "%s"', (over, label) => {
    show([one({ open_24_7: false, open_now: null, emergency_department: null, ...over })]);
    expect(screen.getByText(label)).toBeInTheDocument();
  });
  it('says nothing about what the data does not say', () => {
    const { container } = show([one({ open_24_7: false, open_now: null, emergency_department: null, rating: null })]);
    expect(container.querySelectorAll('.chip')).toHaveLength(0);
  });
  it('has Call, Directions and Website only when they are usable', () => {
    show([one({ phone: '+91 80 1234 5678; +91 80 0000 0000', call_url: 'tel:+918012345678', website: 'https://hospital.example/' })]);
    const call = screen.getByRole('link', { name: /Call \+91 80 1234 5678/ });
    expect(call).toHaveAttribute('href', 'tel:+918012345678');
    expect(screen.getByRole('link', { name: /Website/ })).toHaveAttribute('href', 'https://hospital.example/');
    expect(screen.getByRole('link', { name: /Directions/ })).toHaveAttribute('target', '_blank');
  });
  it('shows no Call button when there is no number (the server sends an empty call_url)', () => {
    show([one({ phone: '', call_url: '', website: '' })]);
    expect(screen.queryByRole('link', { name: /Call/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Website/ })).not.toBeInTheDocument();
  });
  it.each(['javascript:alert(1)', 'data:text/html,x', 'vbscript:x', 'file:///etc/passwd', '//evil.example'])('never links to %s', (bad) => {
    show([one({ website: bad, call_url: bad, directions_url: bad })]);
    expect(screen.queryAllByRole('link').filter((a) => /^(javascript|data|vbscript|file):|^\/\//i.test(a.getAttribute('href') ?? ''))).toEqual([]);
  });
});
describe('the list', () => {
  it('numbers the places and names the data source with the licence link for OpenStreetMap', () => {
    show(real.facilities);
    const list = screen.getByRole('region', { name: 'Nearest hospitals' });
    expect(within(list).getAllByRole('heading', { level: 4 })).toHaveLength(real.facilities.length);
    expect(within(list).getByRole('link', { name: '© OpenStreetMap contributors' })).toHaveAttribute('href', 'https://www.openstreetmap.org/copyright');
    expect(within(list).getByText(/Distances are in a straight line/)).toBeInTheDocument();
  });
  it('shows the attribution text of any other source as it is given', () => {
    show([one({ provider: 'google' })], 'Google Maps');
    expect(screen.getByText('Google Maps')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /OpenStreetMap/ })).not.toBeInTheDocument();
  });
});
describe('the map', () => {
  it('is offered for OpenStreetMap data, loaded only after a click, and can be hidden again', async () => {
    const user = userEvent.setup();
    show(real.facilities);
    expect(screen.queryByTestId('map')).not.toBeInTheDocument(); // nothing is downloaded until asked for
    const button = screen.getByRole('button', { name: 'Show on map' });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    await user.click(button);
    expect(await screen.findByTestId('map')).toBeInTheDocument();
    expect(screen.getByText(/map pictures come from OpenStreetMap's servers/)).toBeInTheDocument(); // the privacy note appears with it
    await user.click(screen.getByRole('button', { name: 'Hide map' }));
    expect(screen.queryByTestId('map')).not.toBeInTheDocument();
  });
  it('is not offered for Google data: its terms do not allow showing it on another map', () => {
    show([one({ provider: 'google' })], 'Google Maps');
    expect(screen.queryByRole('button', { name: /map/i })).not.toBeInTheDocument();
  });
  it('is not offered when even one place came from Google', () => {
    show([one({ provider: 'nominatim' }), one({ provider: 'google', name: 'Other' })]);
    expect(screen.queryByRole('button', { name: /map/i })).not.toBeInTheDocument();
  });
  it('links to more results in Google Maps (a link out, not Google data drawn here)', () => {
    show(real.facilities);
    expect(screen.getByRole('link', { name: /More in Google Maps/ })).toHaveAttribute('href', real.fallback.maps_search);
  });
});
