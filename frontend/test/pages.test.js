import { screen, waitFor, within } from '@testing-library/dom';
import userEvent from '@testing-library/user-event';
import { fixture, mockServer, mountApp, setRegion } from './helpers.js';

function open(route = '', region = 'IN', routes = {}) {
  window.location.hash = route ? `#/${route}` : '';
  setRegion(region);
  const server = mockServer(routes);
  const user = userEvent.setup();
  const view = mountApp();
  return { server, user, ...view };
}
const nav = () => screen.getByRole('navigation', { name: 'Main' });

const dashboardRoutes = (over = {}) => ({ ...over }); // the dashboard reads nothing from the server beyond the status check every page shares

describe('the dashboard', () => {
  it('has the welcome, the title, a concrete description and the two main actions', () => {
    open('', 'IN', dashboardRoutes());
    expect(screen.getByRole('heading', { level: 1, name: 'HealthAssist AI' })).toBeInTheDocument();
    expect(screen.getByText('Welcome.')).toBeInTheDocument();
    expect(screen.getByText(/Health questions answered from WHO, NHS, MedlinePlus and NIH pages/)).toBeInTheDocument();
    expect(screen.getByText(/it cannot diagnose, and it cannot call or send help/)).toBeInTheDocument();
    const ask = screen.getAllByRole('link', { name: /Ask a health question/ }).filter((a) => a.classList.contains('btn'));
    expect(ask[0]).toHaveAttribute('href', '#/assistant');
    const finder = screen.getAllByRole('link', { name: /Find hospitals/ }).filter((a) => a.classList.contains('btn'));
    expect(finder[0]).toHaveAttribute('href', '#/hospitals');
  });
  it('shows the emergency numbers for the region near the top, as tap-to-call links, with what the site cannot do', () => {
    open('', 'IN', dashboardRoutes());
    const strip = screen.getByRole('region', { name: /In an emergency, call now/ });
    expect(within(strip).getByRole('link', { name: /Call 112/ })).toHaveAttribute('href', 'tel:112');
    expect(within(strip).getByRole('link', { name: /Call 108/ })).toHaveAttribute('href', 'tel:108');
    expect(within(strip).getByText(/cannot contact emergency services or send an ambulance/)).toBeInTheDocument();
    expect(within(strip).getByRole('link', { name: /Emergency numbers, sources and nearby hospitals/ })).toHaveAttribute('href', '#/emergency');
  });
  it('offers each feature as a link to its own page', () => {
    open('', 'IN', dashboardRoutes());
    const tiles = screen.getByRole('region', { name: 'What you can do here' });
    const found = within(tiles)
      .getAllByRole('link')
      .map((a) => [a.querySelector('.tile-title').textContent, a.getAttribute('href')]);
    expect(found).toEqual([
      ['AI Health Assistant', '#/assistant'],
      ['Emergency Assistance', '#/emergency'],
      ['Symptom Information', '#/assistant'],
      ['Medical Knowledge', '#/assistant'],
      ['Find Nearby Hospitals', '#/hospitals'],
      ['Ambulance Information', '#/ambulance'],
    ]);
  });
  it('has no Status section, no server figures and no invented statistic', async () => {
    const { server } = open('', 'IN', dashboardRoutes());
    await waitFor(() => expect(server.calls.length).toBeGreaterThan(0));
    const main = screen.getByRole('main');
    expect(within(main).queryByRole('heading', { name: 'Status' })).not.toBeInTheDocument();
    expect(within(main).queryByRole('table')).not.toBeInTheDocument();
    for (const text of [/What is connected right now/, /read from the server when this page opened/, /Hospital directory/, /Doctor and appointment data/, /Ambulance(?! Information)/, /AI model/, /Emergency check/, /records\./, /provider listings/, /Could not be read right now/, /Checking/, /Dispatch not connected/, /No live integration/]) {
      expect(main.textContent, String(text)).not.toMatch(text);
    }
    expect(main.querySelector('.status-table, [class*="status"]')).toBeNull();
    const prose = [...main.querySelectorAll('.dash-hero, .tiles')].map((el) => el.textContent).join(' ');
    expect(prose).not.toMatch(/\d{2,}/); // not one number in the welcome or the tiles that could be mistaken for a statistic (the call buttons carry 112 and 108)
    expect(main.textContent).not.toMatch(/patients helped|successful diagnos|ambulances dispatched|hospitals verified|happy|customers|reviews|trusted by/i);
  });
  it('asks the server for nothing but the status check and the login check that every page shares', async () => {
    const { server } = open('', 'IN', dashboardRoutes());
    await waitFor(() => expect(server.calls.length).toBeGreaterThan(0));
    await new Promise((r) => setTimeout(r, 50));
    expect(server.calls.every((c) => c.method === 'GET' && (c.path === '/api/health' || c.path === '/api/auth/me'))).toBe(true);
  });
  it('the footer follows the feature tiles directly, with no section in between', () => {
    open('', 'IN', dashboardRoutes());
    const page = screen.getByRole('main').querySelector('.dashboard');
    expect([...page.children].map((el) => el.className.split(' ')[0])).toEqual(['dash-hero', 'callout', 'section']);
    expect(page.lastElementChild.querySelector('.tiles')).not.toBeNull();
  });
});

describe('the footer', () => {
  it('has quick links, outside resources that open safely, the notices and the legal pages', () => {
    open('', 'IN', dashboardRoutes());
    const footer = screen.getByRole('contentinfo');
    const quick = within(within(footer).getByRole('navigation', { name: 'Quick links' }));
    expect(quick.getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['#/', '#/assistant', '#/emergency', '#/hospitals', '#/about', '#/help']);
    for (const host of ['who.int', 'nhs.uk', 'medlineplus.gov']) {
      const link = within(footer).getByRole('link', { name: new RegExp(host.replace('.', '\\.')) });
      expect(link).toHaveAttribute('href', `https://www.${host}`.replace('www.medlineplus', 'medlineplus'));
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', expect.stringContaining('noopener'));
    }
    expect(within(footer).getByText('Not a diagnostic tool')).toBeInTheDocument();
    expect(within(footer).getByText(/Your messages are not saved/)).toBeInTheDocument();
    expect(within(footer).getByRole('link', { name: 'Privacy policy' })).toHaveAttribute('href', '#/privacy');
    expect(within(footer).getByRole('link', { name: 'Terms and conditions' })).toHaveAttribute('href', '#/terms');
    expect(within(footer).getByRole('link', { name: 'Disclaimer' })).toHaveAttribute('href', '#/disclaimer');
    expect(within(footer).getByText(new RegExp(`© ${new Date().getFullYear()} HealthAssist AI`))).toBeInTheDocument();
    expect(footer.textContent).not.toMatch(/all rights reserved|made with|powered by/i);
  });
});

describe('navigation', () => {
  it('marks the current page, and the links go where they say', async () => {
    const { user } = open('', 'IN', dashboardRoutes());
    expect(within(nav()).getByRole('link', { name: /Home/ })).toHaveAttribute('aria-current', 'page');
    expect(within(nav()).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['#/', '#/assistant', '#/emergency', '#/hospitals', '#/ambulance']);
    const go = async (name, heading) => {
      await user.click(within(nav()).getByRole('link', { name }));
      expect(await screen.findByRole('heading', { level: 1, name: heading })).toBeInTheDocument();
      expect(within(nav()).getByRole('link', { name })).toHaveAttribute('aria-current', 'page');
    };
    await go(/AI Assistant/, 'AI Health Assistant');
    expect(within(nav()).getByRole('link', { name: /Home/ })).not.toHaveAttribute('aria-current');
    await go(/Emergency/, 'Emergency assistance');
    await go(/Hospitals/, 'Find hospitals');
    await go(/Ambulance/, 'Ambulance information');
  });
  it('the old Recommendations, Doctor and Appointment addresses show the dashboard, and the navigation has no such links', async () => {
    for (const route of ['recommend', 'doctors', 'appointments']) {
      const { unmount } = open(route, 'IN', dashboardRoutes());
      expect(within(nav()).queryByRole('link', { name: /Recommendations|Availability/ })).not.toBeInTheDocument();
      expect(screen.getByRole('heading', { level: 1, name: 'HealthAssist AI' })).toBeInTheDocument();
      unmount();
    }
  });
  it('a call to action on the dashboard opens the chat', async () => {
    const { user } = open('', 'IN', dashboardRoutes());
    await user.click(screen.getAllByRole('link', { name: /Ask a health question/ }).filter((a) => a.classList.contains('btn'))[0]);
    expect(await screen.findByLabelText('Your message')).toBeInTheDocument();
  });
  it('shows the dashboard for an address it does not know', () => {
    window.location.hash = '#/nonsense';
    mockServer(dashboardRoutes());
    mountApp();
    expect(screen.getByRole('heading', { level: 1, name: 'HealthAssist AI' })).toBeInTheDocument();
  });
  it('gives every page its own title, and moves focus to the new page heading', async () => {
    const { user } = open('', 'IN', dashboardRoutes());
    expect(document.title).toBe('HealthAssist AI');
    await user.click(within(nav()).getByRole('link', { name: /Emergency/ }));
    await waitFor(() => expect(document.title).toBe('Emergency assistance · HealthAssist AI'));
    expect(screen.getByRole('heading', { level: 1 })).toHaveFocus();
  });
  it('the conversation survives a visit to another page', async () => {
    const { user } = open('assistant', 'IN', { 'POST /api/assistant/message': () => ({ json: fixture('api_assistant_greeting') }) });
    await user.click(screen.getByLabelText('Your message'));
    await user.paste('hello there');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    await screen.findByText('hello there');
    await screen.findByText('General conversation');
    await user.click(within(nav()).getByRole('link', { name: /Ambulance/ }));
    await screen.findByRole('heading', { level: 1, name: 'Ambulance information' });
    await user.click(within(nav()).getByRole('link', { name: /AI Assistant/ }));
    expect(await screen.findByText('hello there')).toBeInTheDocument();
    expect(screen.getByText('General conversation')).toBeInTheDocument();
  });
  it('"Skip to main content" moves focus without changing the page address', async () => {
    const { user } = open('help');
    await user.click(screen.getByRole('link', { name: 'Skip to main content' }));
    expect(screen.getByRole('main')).toHaveFocus();
    expect(window.location.hash).toBe('#/help');
  });
  it('a page that needs an id re-draws when only the id changes', async () => {
    open('hospital?id=osm-way-38750705', 'IN', { 'GET /api/hospitals/osm-way-38750705': () => ({ json: fixture('api_hospital_detail') }) });
    expect(await screen.findByRole('heading', { level: 2, name: 'Vydehi Superspeciality Hospital' })).toBeInTheDocument();
    window.location.hash = '#/hospital?id=other';
    expect(await screen.findByText(/could not be found|not found/i)).toBeInTheDocument();
  });
});

describe('emergency numbers: no call button or pop-up in the navbar', () => {
  const PAGES = ['', 'assistant', 'emergency', 'hospitals', 'ambulance', 'about', 'help', 'privacy', 'terms', 'disclaimer', 'login', 'signup'];
  const WITH_REGION_MENU = ['assistant', 'emergency', 'hospitals'];

  it('the navbar holds page links and the account options only: no call link, no dialog', () => {
    for (const route of PAGES) {
      const { unmount } = open(route, 'IN', dashboardRoutes());
      expect(within(nav()).queryByRole('button', { name: /call/i })).not.toBeInTheDocument();
      expect(within(nav()).queryAllByRole('link').filter((a) => (a.getAttribute('href') ?? '').startsWith('tel:'))).toHaveLength(0);
      expect(within(nav()).queryByRole('dialog')).not.toBeInTheDocument();
      unmount();
    }
  });
  it('every page still has the numbers for the region in its footer, as tap-to-call links', () => {
    for (const route of PAGES) {
      const { unmount } = open(route, 'IN', dashboardRoutes());
      const footer = within(screen.getByRole('contentinfo'));
      expect(footer.getByText(/In an emergency call/)).toBeInTheDocument();
      expect(footer.getByRole('link', { name: /112 national emergency/ })).toHaveAttribute('href', 'tel:112');
      expect(footer.getByRole('link', { name: /108 ambulance/ })).toHaveAttribute('href', 'tel:108');
      unmount();
    }
  });
  it('there is no emergency strip under the navbar; the region menu is on the pages that use it', () => {
    for (const route of PAGES) {
      const { unmount } = open(route, 'IN', dashboardRoutes());
      expect(screen.queryByRole('region', { name: 'Emergency numbers' })).not.toBeInTheDocument();
      expect(screen.queryByText('In an emergency, call now:')).not.toBeInTheDocument();
      if (WITH_REGION_MENU.includes(route)) expect(within(screen.getByRole('main')).getByLabelText('Region')).toHaveValue('IN');
      else expect(screen.queryByLabelText('Region')).not.toBeInTheDocument();
      unmount();
    }
  });
  it('changing the region changes the footer numbers at once, is remembered, and carries over to the dashboard', async () => {
    const { user } = open('assistant', 'IN', dashboardRoutes());
    const select = screen.getByLabelText('Region');
    await user.selectOptions(select, 'GB');
    const footer = within(screen.getByRole('contentinfo'));
    expect(footer.getByRole('link', { name: /999/ })).toHaveAttribute('href', 'tel:999');
    expect(footer.queryByRole('link', { name: /108/ })).not.toBeInTheDocument();
    expect(screen.getByLabelText('Region')).toBe(select);
    expect(localStorage.getItem('healthcare-assistant.region')).toBe('GB');
    await user.click(within(nav()).getByRole('link', { name: /Home/ }));
    await screen.findByRole('heading', { level: 1, name: 'HealthAssist AI' });
    expect(within(screen.getByRole('contentinfo')).getByRole('link', { name: /999/ })).toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: /In an emergency, call now/ })).getByRole('link', { name: /Call 999/ })).toHaveAttribute('href', 'tel:999');
  });
});

describe('on a narrow screen', () => {
  it('the menu button shows and hides the links', async () => {
    const { user } = open('', 'IN', dashboardRoutes());
    const toggle = screen.getByRole('button', { name: 'Menu' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(nav()).not.toHaveClass('open');
    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(nav()).toHaveClass('open');
    await user.click(within(nav()).getByRole('link', { name: /AI Assistant/ }));
    await waitFor(() => expect(nav()).not.toHaveClass('open'));
  });
});

describe('text pages', () => {
  it('About says where the information comes from, how it works and what it cannot do', () => {
    open('about');
    expect(screen.getByRole('heading', { level: 2, name: 'Where the information comes from' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: 'How it works' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: 'What it cannot do' })).toBeInTheDocument();
    expect(screen.getByText(/It cannot diagnose/)).toBeInTheDocument();
    expect(screen.getByText(/cannot call emergency services, send, book or track an ambulance/)).toBeInTheDocument();
    expect(screen.getByText(/All of them are unverified/)).toBeInTheDocument();
  });
  it('Help answers questions, each one opening on its own', async () => {
    const { user } = open('help');
    const questions = screen.getAllByText(/\?$|^My browser/, { selector: 'summary' });
    expect(questions.length).toBeGreaterThanOrEqual(6);
    const first = questions[0].closest('details');
    expect(first).not.toHaveAttribute('open');
    await user.click(questions[0]);
    expect(first).toHaveAttribute('open');
    expect(screen.getByText(/in the footer of every page and on every emergency reply/)).toBeInTheDocument();
    expect(screen.getByText('Can this site call an ambulance?')).toBeInTheDocument();
    expect(screen.queryByText(/for availability\?/)).not.toBeInTheDocument();
  });
  it('the privacy policy lists what happens to messages and location, matching what the system does', () => {
    open('privacy');
    expect(screen.getByRole('heading', { level: 1, name: 'Privacy policy' })).toBeInTheDocument();
    expect(screen.getByText(/They are not saved there/)).toBeInTheDocument();
    expect(screen.getByText(/does not write your messages or your location to its logs/)).toBeInTheDocument();
    expect(screen.getByText(/rounded to about 100 m/)).toBeInTheDocument();
    expect(screen.getByText(/never in a link|not stored, logged or put in a link/)).toBeInTheDocument();
    expect(screen.getAllByText(/OpenStreetMap/, { selector: 'li' })).toHaveLength(3); // the typed place, the pharmacies and other places search, and the map pictures
  });
  it('the terms and conditions page exists and says what the service is and is not', () => {
    open('terms');
    expect(screen.getByRole('heading', { level: 1, name: 'Terms and conditions' })).toBeInTheDocument();
    for (const name of ['What this service is', 'Not medical advice', 'What this service does not provide', 'Accuracy of the information', 'Your use of the service', 'Availability and changes']) {
      expect(screen.getByRole('heading', { level: 2, name })).toBeInTheDocument();
    }
    expect(screen.getByText(/Calling, sending, booking or tracking an ambulance/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'privacy policy' })).toHaveAttribute('href', '#/privacy');
    expect(screen.getByRole('link', { name: 'disclaimer' })).toHaveAttribute('href', '#/disclaimer');
  });
  it('Disclaimer repeats the medical disclaimer, the limits of the map data and that the emergency check can miss things', () => {
    open('disclaimer');
    expect(screen.getByText(/not medical advice or a diagnosis/)).toBeInTheDocument();
    expect(screen.getByText(/can be out of date/)).toBeInTheDocument();
    expect(screen.getByText(/can miss emergencies/)).toBeInTheDocument();
  });
  it('no page uses dashes as punctuation in its words, emoji or the "Made with AI" kind of tag', () => {
    for (const route of ['about', 'help', 'privacy', 'terms', 'disclaimer']) {
      const { unmount } = open(route);
      const text = screen.getByRole('main').textContent;
      expect(text, route).not.toMatch(/—|–/); // em and en dashes
      expect(text, route).not.toMatch(/[\u{1F300}-\u{1FAFF}☀-➿]/u);
      expect(document.body.textContent, route).not.toMatch(/made with ai|built with ai|powered by ai/i);
      unmount();
    }
  });
});
