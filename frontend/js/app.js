// Puts the site together: the stores, the navbar, the footer and whichever page the address (#/...) asks for.
import { createSiteFooter } from './components/siteFooter.js';
import { createSiteHeader } from './components/siteHeader.js';
import { h } from './dom.js';
import { hrefFor, parseQuery, parseRoute } from './router.js';
import { createAssistant } from './state/assistant.js';
import { createAuth } from './state/auth.js';
import { createHealth } from './state/health.js';
import { createRegion } from './state/region.js';
import { createTheme } from './state/theme.js';
import { ambulancePage } from './pages/ambulancePage.js';
import { assistantPage } from './pages/assistantPage.js';
import { emergencyPage } from './pages/emergencyPage.js';
import { homePage } from './pages/home.js';
import { hospitalDetailPage } from './pages/hospitalDetailPage.js';
import { hospitalsPage } from './pages/hospitalsPage.js';
import { loginPage, signupPage } from './pages/authPages.js';
import { aboutPage, disclaimerPage, helpPage, privacyPage, termsPage } from './pages/info.js';

const DEFAULT_MAX_CHARS = 2000;

const TITLES = {
  home: 'HealthAssist AI',
  assistant: 'AI Assistant · HealthAssist AI',
  emergency: 'Emergency assistance · HealthAssist AI',
  hospitals: 'Find Hospitals · HealthAssist AI',
  hospital: 'Hospital details · HealthAssist AI',
  ambulance: 'Ambulance information · HealthAssist AI',
  about: 'About · HealthAssist AI',
  help: 'Help · HealthAssist AI',
  privacy: 'Privacy policy · HealthAssist AI',
  terms: 'Terms and conditions · HealthAssist AI',
  disclaimer: 'Disclaimer · HealthAssist AI',
  login: 'Log in · HealthAssist AI',
  signup: 'Sign up · HealthAssist AI',
};

/** Builds the whole site inside `root`. Returns { destroy() }. */
export function createApp(root) {
  const region = createRegion();
  const health = createHealth();
  const maxChars = () => health.get().health?.limits?.max_message_chars ?? DEFAULT_MAX_CHARS;
  // the conversation lives here, not in the chat page, so it survives a trip to another page and back
  const assistant = createAssistant({ getRegion: region.get, getMaxChars: maxChars, onUnreachable: () => health.recheck() });
  const auth = createAuth();
  const ctx = { assistant, health, region, maxChars, auth };

  const theme = createTheme();
  const header = createSiteHeader({ auth, theme });
  const footer = createSiteFooter({ region: region.get() });
  const unsubscribeRegion = region.subscribe(footer.setRegion);
  const main = h('main', { id: 'main', tabindex: '-1' });
  const skip = h(
    'a',
    {
      class: 'skip-link',
      href: '#/',
      onclick: (e) => {
        e.preventDefault(); // a "#main" link would change the page address, and this router reads it
        main.focus();
      },
    },
    'Skip to main content',
  );
  root.replaceChildren(skip, header.el, main, footer.el);

  const PAGES = {
    home: homePage,
    assistant: assistantPage,
    emergency: emergencyPage,
    hospitals: hospitalsPage,
    hospital: hospitalDetailPage,
    ambulance: ambulancePage,
    about: aboutPage,
    help: helpPage,
    privacy: privacyPage,
    terms: termsPage,
    disclaimer: disclaimerPage,
    login: loginPage,
    signup: signupPage,
  };
  let page = null;
  let shown = null;
  let first = true;

  function show() {
    const route = parseRoute(window.location.hash);
    const query = parseQuery(window.location.hash);
    const key = `${route}?${new URLSearchParams(query)}`; // a different id on the same page (a hospital) is a different view
    if (key === shown) return; // the same page again (e.g. the same link clicked twice): keep what the person is typing
    shown = key;
    page?.destroy();
    page = PAGES[route]({ ...ctx, query });
    main.replaceChildren(page.el);
    header.setRoute(route);
    skip.setAttribute('href', hrefFor(route));
    document.title = TITLES[route];
    if (first) {
      first = false;
      return;
    }
    // a new page: back to the top, and the heading focused so screen readers announce where they are
    document.documentElement.scrollTop = 0;
    document.getElementById('page-title')?.focus({ preventScroll: true });
  }
  window.addEventListener('hashchange', show);
  show();

  return {
    destroy() {
      window.removeEventListener('hashchange', show);
      unsubscribeRegion();
      page?.destroy();
      header.destroy();
      health.destroy();
      auth.destroy();
      assistant.destroy();
      theme.destroy();
    },
  };
}
