// End-to-end smoke test: the real site, in a real browser (the Edge that comes with Windows), against the real server.
//
//   terminal 1:  python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log   (serves the site and the API)
//   terminal 2:  cd frontend && npm run e2e
//
// It needs Ollama for the two model-written answers and the internet only for the map pictures and the optional "other places" lookup. The accounts
// step really signs someone up: start the server with AUTH_DB pointing at a throw-away file (e.g.  $env:AUTH_DB="$env:TEMP\e2e_users.sqlite3") so no
// test person lands in the real accounts. The GPS position is faked (a public landmark in Bengaluru): nothing about anybody's real position is used.
// Screenshots go to e2e/out/ (set E2E_OUT to change that).
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, firefox, webkit, devices } from 'playwright-core';

const BASE = process.env.E2E_URL ?? 'http://127.0.0.1:8000/';
const OUT = process.env.E2E_OUT ?? path.join(path.dirname(fileURLToPath(import.meta.url)), 'out');
const ENGINE = process.env.E2E_ENGINE ?? 'chromium'; // chromium (the Edge/Chrome on this PC) | firefox | webkit (the engine of Safari)
const CHANNEL = process.env.E2E_BROWSER ?? 'msedge'; // for chromium only: or 'chrome'
const { defaultBrowserType: _ignored, ...DEVICE_OPTIONS } = process.env.E2E_DEVICE ? (devices[process.env.E2E_DEVICE] ?? {}) : {};
const DEVICE = process.env.E2E_DEVICE && devices[process.env.E2E_DEVICE] ? DEVICE_OPTIONS : null; // e.g. 'iPhone 13', 'Pixel 7': phone size, touch, phone user agent
if (process.env.E2E_DEVICE && !DEVICE) throw new Error(`unknown E2E_DEVICE ${process.env.E2E_DEVICE}`);
const LANDMARK = { latitude: 12.9716, longitude: 77.5946 };
mkdirSync(OUT, { recursive: true });

let failures = 0;
const check = (ok, what) => {
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${what}`);
  if (!ok) failures += 1;
};
const shot = (page, name, opts = {}) => page.screenshot({ path: path.join(OUT, `${name}.png`), ...opts });
const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

async function newPage(browser, { route = '', geolocation = LANDMARK, viewport = { width: 1280, height: 900 }, colorScheme = 'light' } = {}) {
  const context = await browser.newContext({
    ...(DEVICE ?? {}),
    locale: 'en-IN',
    ...(DEVICE ? {} : { viewport }),
    colorScheme,
    ...(geolocation ? { geolocation, permissions: ['geolocation'] } : { permissions: [] }),
  });
  const page = await context.newPage();
  const problems = [];
  const urls = [];
  const posts = [];
  page.on('pageerror', (e) => problems.push(`page error: ${e.message}`));
  // Playwright's WebKit injects a <style> element when it takes a screenshot and our strict policy (style-src 'self') refuses it: a tool artifact, proven
  // by taking a screenshot of an otherwise silent page, so that one message is not counted against the site.
  const toolNoise = (text) => ENGINE === 'webkit' && /Refused to apply a stylesheet because its hash, its nonce, or 'unsafe-inline'/.test(text);
  page.on('console', (m) => m.type() === 'error' && !toolNoise(m.text()) && problems.push(`console error: ${m.text()}`));
  page.on('request', (r) => {
    urls.push(r.url());
    if (r.method() === 'POST') posts.push(new URL(r.url()).pathname);
  });
  await page.goto(route ? `${BASE}#/${route}` : BASE);
  await page.getByRole('heading', { level: 1 }).waitFor();
  return { context, page, problems, urls, posts };
}

// Click a link of the main navigation, opening the phone menu first when the links are folded away (the real flow on a small screen).
async function goTo(page, name) {
  const nav = page.getByRole('navigation', { name: 'Main' });
  if (await nav.isHidden()) await page.getByRole('button', { name: 'Menu' }).click();
  await nav.getByRole('link', { name }).click();
}

// The header, with the phone menu opened first when it is folded (the name chip and "Log out" live inside it on a small screen).
async function banner(page) {
  const menu = page.getByRole('button', { name: 'Menu' });
  if ((await menu.isVisible()) && (await menu.getAttribute('aria-expanded')) !== 'true') await menu.click();
  return page.getByRole('banner');
}

// Wait until something shows in the header. On a phone the menu may close itself when the page changes, so open it again while waiting.
async function bannerWait(page, find, timeout = 30_000) {
  const end = Date.now() + timeout;
  for (;;) {
    const target = find(await banner(page));
    if (await target.isVisible()) return;
    if (Date.now() > end) throw new Error(`not shown in the header within ${timeout} ms: ${target}`);
    await page.waitForTimeout(250);
  }
}

async function say(page, text) {
  await page.getByLabel('Your message').fill(text);
  await page.getByRole('button', { name: 'Send' }).click();
}

// What the browser really draws: no gradient anywhere, no pill-shaped control, no emoji or em dash in the visible text.
async function designChecks(page, where) {
  const found = await page.evaluate(() => {
    const out = { gradients: 0, pills: [], badText: 0 };
    for (const el of document.querySelectorAll('body *')) {
      const s = getComputedStyle(el);
      if (/gradient/.test(s.backgroundImage)) out.gradients += 1;
      const isControl = el.matches('a.btn, button, .tag, .chip, .chip-button, .nav-link, input, select, textarea');
      const r = el.getBoundingClientRect();
      if (isControl && r.height > 0 && parseFloat(s.borderTopLeftRadius) >= r.height / 2 && r.width > r.height * 1.2) out.pills.push(el.className || el.tagName);
    }
    const text = document.body.innerText;
    out.badText = (text.match(/[—–]|[\u{1F300}-\u{1FAFF}☀-➿]/gu) ?? []).length;
    return out;
  });
  check(found.gradients === 0, `${where}: no gradient is drawn`);
  check(found.pills.length === 0, `${where}: no pill-shaped control ${found.pills.slice(0, 3).join(',')}`);
  check(found.badText === 0, `${where}: no emoji or em or en dash in the visible text`);
}

const launcher = { chromium, firefox, webkit }[ENGINE];
if (!launcher) throw new Error(`unknown E2E_ENGINE ${ENGINE}`);
const browser = await launcher.launch({ headless: true, ...(ENGINE === 'chromium' ? { channel: CHANNEL } : {}) });
console.log(`browser: ${ENGINE}${ENGINE === 'chromium' ? ` (${CHANNEL})` : ''} ${browser.version()}${DEVICE ? `, emulating ${process.env.E2E_DEVICE}` : ''}`);
try {
  // ------------------------------------------------------------ 1. the dashboard
  {
    const { context, page, problems } = await newPage(browser);
    await page.getByRole('region', { name: 'What you can do here' }).waitFor();
    await shot(page, '00-dashboard');
    await shot(page, '00-dashboard-full', { fullPage: true });
    check((await page.getByRole('heading', { level: 1 }).innerText()) === 'HealthAssist AI', 'the dashboard title is "HealthAssist AI"');
    check((await page.getByRole('region', { name: 'What you can do here' }).getByRole('link').count()) === 6, 'six feature tiles');
    const strip = page.getByRole('region', { name: /In an emergency, call now/ });
    check((await strip.getByRole('link', { name: /Call 112/ }).getAttribute('href')) === 'tel:112' && (await strip.getByRole('link', { name: /Call 108/ }).getAttribute('href')) === 'tel:108', 'the emergency numbers are tap-to-call links near the top');
    check((await page.getByRole('heading', { name: 'Status' }).count()) === 0 && (await page.getByRole('table').count()) === 0, 'the dashboard has no Status section and no table');
    check(!/Hospital directory|Doctor and appointment data|AI model|Emergency check|records\./.test(await page.getByRole('main').innerText()), 'the dashboard shows no server status or record counts');
    check((await page.getByRole('navigation', { name: 'Main' }).getByRole('link').count()) === 5, 'five navigation links');
    check(await page.getByRole('contentinfo').getByRole('link', { name: 'Terms and conditions' }).isVisible() && (await page.getByRole('contentinfo').getByRole('link', { name: 'Privacy policy' }).isVisible()), 'the footer links to the privacy policy and the terms and conditions');
    check((await page.getByText(/made with|built with|powered by/i).count()) === 0, 'no "made with" tag');
    check((await overflow(page)) <= 0, `no sideways scrolling on the dashboard (${await overflow(page)}px)`);
    await designChecks(page, 'dashboard');
    check(problems.length === 0, `no console errors on the dashboard ${problems.join(' | ')}`);
    await context.close();
  }

  // ------------------------------------------------------------ 2. a health question, a symptom report, and the conversation surviving a trip
  {
    const { context, page, problems } = await newPage(browser, { route: 'assistant' });
    check((await page.getByText('In an emergency, call now:').count()) === 0, 'no emergency strip under the navbar of the chat page');
    await say(page, 'What are the symptoms of asthma?');
    await page.getByText('General medical information').waitFor({ timeout: 130_000 });
    await shot(page, '01-answer');
    const sources = page.getByRole('region', { name: 'Sources' });
    check((await sources.getByRole('link').count()) > 0, 'the answer lists its sources as links');
    check((await sources.getByText(/collected \d{4}-\d\d-\d\d/).count()) > 0, 'each source shows the date the server recorded');
    check((await page.getByText(/This is general educational information/).count()) === 1, 'the disclaimer is shown once in the reply');
    check((await page.getByText(/^Sources:/).count()) === 0, "the server's plain-text source list is not shown twice");

    await say(page, 'I have a headache and fever since yesterday');
    await page.getByText('Symptom-related information').waitFor({ timeout: 130_000 });
    await shot(page, '02-symptoms');
    check(await page.getByRole('region', { name: 'What I understood' }).isVisible(), 'a symptom report shows what the language step understood');
    check((await page.getByRole('region', { name: 'Experimental symptom category' }).count()) === 0 && (await page.getByText('How this reply was made').count()) === 0, 'technical details are not shown to ordinary visitors');
    check((await page.getByRole('heading', { name: 'Symptoms and possible causes' }).count()) === 1 && (await page.getByRole('heading', { name: 'Emergency assessment' }).count()) >= 1, 'the reply is divided into headed parts');
    check((await page.getByText(/possible matches|typhoid|malaria/i).count()) === 0, 'no disease name is offered as a match');

    await goTo(page, /Ambulance/);
    await page.getByRole('heading', { level: 1, name: 'Ambulance information' }).waitFor();
    await goTo(page, /AI Assistant/);
    check(await page.getByText('Symptom-related information').waitFor({ state: 'visible', timeout: 5000 }).then(() => true, () => false), 'the conversation is still there after visiting another page');
    check(problems.length === 0, `no console errors on the chat path ${problems.join(' | ')}`);
    await context.close();
  }

  // ------------------------------------------------------------ 3. an emergency message: the server flags it, the page shows it first
  {
    const { context, page, problems, urls, posts } = await newPage(browser, { route: 'assistant' });
    await say(page, 'my father has crushing chest pain and is sweating');
    const alert = page.getByRole('alert').filter({ hasText: 'This may be an emergency' });
    await alert.waitFor({ timeout: 30_000 });
    await shot(page, '03-emergency', { fullPage: true });
    check((await alert.getByRole('link', { name: /Call 112/ }).getAttribute('href')) === 'tel:112', 'the call button for 112 is there at once');
    check((await alert.getByRole('link', { name: /Call 108/ }).getAttribute('href')) === 'tel:108', 'the ambulance number 108 is a tap away');
    check((await alert.getByText('Emergency guidance').count()) === 1, 'the reply is labelled as emergency guidance');
    check((await alert.getByText(/Verified from official pages on/).count()) === 2, 'each number shows where and when it was verified');
    check((await alert.getByText(/Ambulance (dispatch|booking|tracking)|cannot contact emergency services/).count()) === 0, 'the alert repeats none of the ambulance statements');
    await alert.getByText(/Tell the operator where you are/).waitFor({ timeout: 15_000 });
    check(true, 'the emergency instructions arrive in the same reply');
    check((await alert.getByRole('button').count()) === 0, 'the alert has no booking, dispatch or tracking button');
    await page.getByRole('region', { name: 'Nearby hospitals' }).waitFor({ timeout: 40_000 });
    check(posts.filter((p) => p === '/api/emergency/nearby-hospitals').length === 1, 'with location allowed, the nearest hospitals are listed once, without a press');
    check(urls.every((u) => !/12\.97|77\.59|chest/i.test(u)), 'no URL contains a position or the message');
    check(problems.length === 0, `no console errors on the emergency chat ${problems.join(' | ')}`);
    await context.close();
  }

  // ------------------------------------------------------------ 4. the Emergency page: numbers, nearest hospitals, a blocked location
  {
    const { context, page, problems } = await newPage(browser, { route: 'emergency' });
    await page.getByRole('link', { name: /Call 112/ }).first().waitFor();
    await page.getByRole('heading', { level: 2, name: 'Where these numbers come from' }).waitFor();
    check((await page.getByRole('link', { name: /Call 112/ }).first().getAttribute('href')) === 'tel:112', 'the emergency page has tap-to-call numbers');
    check((await page.getByRole('region', { name: 'Nearest hospitals' }).count()) === 0, 'no hospital search has run: the position was not asked for on load');
    await page.getByRole('button', { name: 'Find nearest hospitals' }).click();
    const list = page.getByRole('region', { name: 'Nearest hospitals' });
    await list.waitFor({ timeout: 40_000 });
    const cards = await list.getByRole('heading', { level: 3 }).count();
    check(cards >= 1, `nearest hospitals appeared after the button press (${cards} shown)`);
    check((await page.getByText('While you call').count()) === 1, 'the instructions are shown with the list');
    check((await list.getByText('Unverified', { exact: true }).count()) === cards, 'every hospital is labelled unverified');
    check((await list.getByRole('link', { name: /Directions/ }).first().getAttribute('href'))?.startsWith('https://www.google.com/maps/dir/'), 'directions links point to Google Maps directions');
    await list.getByRole('button', { name: 'Show on map' }).click();
    await page.locator('.leaflet-container').waitFor({ timeout: 15_000 });
    await page.waitForTimeout(1500);
    const pins = await page.locator('.map-pin').count();
    check(pins === cards, `the map shows one numbered pin per hospital (${pins}/${cards})`);
    await shot(page, '04-emergency-page', { fullPage: true });
    check(problems.every((p) => /tile\.openstreetmap|ERR_|net::/i.test(p)), `no console errors on the emergency page ${problems.join(' | ')}`);
    await context.close();
  }
  {
    const { context, page } = await newPage(browser, { route: 'emergency', geolocation: null });
    await page.getByRole('button', { name: 'Find nearest hospitals' }).click();
    await page.getByText(/Location access is blocked|could not work out where you are|took too long/).first().waitFor({ timeout: 30_000 });
    check(true, 'a blocked location is explained in plain words');
    await page.getByRole('radio', { name: 'Type my location' }).check();
    await page.getByLabel('Your location').fill('560001');
    await page.getByRole('button', { name: 'Find nearest hospitals' }).click();
    await page.getByRole('region', { name: 'Nearest hospitals' }).waitFor({ timeout: 40_000 });
    check(true, 'a typed PIN code still finds hospitals when the location is blocked');
    check((await page.getByRole('main').getByText(/Ambulance (dispatch|booking|tracking)|live status could not be loaded/).count()) === 0, 'the emergency page carries none of the removed ambulance statements');
    await shot(page, '05-emergency-pin');
    await context.close();
  }

  // ------------------------------------------------------------ 5. hospital discovery and a hospital's details
  {
    const { context, page, problems } = await newPage(browser, { route: 'hospitals' });
    await page.getByRole('button', { name: 'Find hospitals' }).click();
    const results = page.getByRole('region', { name: 'Hospitals found' });
    await results.waitFor({ timeout: 40_000 });
    await shot(page, '06-hospitals', { fullPage: true });
    check(/straight-line distance/.test(await results.innerText()), 'distances are labelled straight-line');
    check((await results.getByText('Unverified', { exact: true }).count()) > 0 && /Every record is unverified/.test(await page.getByRole('main').innerText()), 'records are labelled unverified');
    check(!/open now|operational|best hospital|safest hospital/i.test(await page.getByRole('main').innerText()), 'no hospital is called open, operational, the best or the safest');
    await results.getByRole('link', { name: /Details/ }).first().click();
    await page.getByRole('heading', { level: 1, name: 'Hospital details' }).waitFor();
    await page.getByText('Call the hospital to confirm').waitFor({ timeout: 15_000 });
    await shot(page, '07-hospital-details', { fullPage: true });
    check((await page.getByRole('main').getByText(/Service availability|Doctors|Appointments/).count()) === 0, 'a hospital page shows the record only: no services, doctors or appointments');
    check((await page.getByRole('main').getByRole('button', { name: /book|reserve|schedule/i }).count()) === 0, 'no booking control on the hospital page');
    check(problems.length === 0, `no console errors on the hospital pages ${problems.join(' | ')}`);
    await context.close();
  }

  // ------------------------------------------------------------ 6. the ambulance page, and the removed pages
  {
    const { context, page, problems } = await newPage(browser, { route: 'hospitals' });
    const nav = await page.getByRole('navigation', { name: 'Main' }).innerText();
    check(!/Recommendations|Availability/.test(nav), 'the navigation has no Recommendations or Availability');
    for (const route of ['recommend', 'doctors', 'appointments']) {
      await page.goto(`${BASE}#/${route}`);
      await page.getByRole('heading', { level: 1, name: 'HealthAssist AI' }).waitFor();
    }
    check(true, 'the old Recommendations, Doctor and Appointment addresses show the dashboard');
    await goTo(page, /Ambulance/);
    await page.getByText('For an ambulance, you must call').waitFor({ timeout: 15_000 });
    const ambulanceText = await page.getByRole('main').innerText();
    check(!/What this site can and cannot do|Ambulance providers|What was looked into|Next steps|Dispatch connected|No ambulance provider information/.test(ambulanceText), 'the ambulance page has none of the removed sections');
    check((await page.getByRole('main').getByRole('button').count()) === 0, 'the ambulance page offers no control');
    check((await page.getByRole('link', { name: /Call 108/ }).first().getAttribute('href')) === 'tel:108', 'the ambulance number is a call link');
    await shot(page, '11-ambulance', { fullPage: true });
    check(problems.length === 0, `no console errors on the ambulance page ${problems.join(' | ')}`);
    await context.close();
  }

  // ------------------------------------------------------------ 8. the legal pages, from the footer
  {
    const { context, page } = await newPage(browser);
    await page.getByRole('contentinfo').getByRole('link', { name: 'Terms and conditions' }).click();
    await page.getByRole('heading', { level: 1, name: 'Terms and conditions' }).waitFor();
    check((await page.getByRole('heading', { level: 2 }).count()) >= 7, 'the terms and conditions page has its sections');
    await page.getByRole('contentinfo').getByRole('link', { name: 'Privacy policy' }).click();
    await page.getByRole('heading', { level: 1, name: 'Privacy policy' }).waitFor();
    check(/not stored, logged or put in a link/.test(await page.getByRole('main').innerText()), 'the privacy policy describes how a location is handled');
    check((await page.locator('link[rel="icon"]').count()) === 1 && (await (await page.request.get(`${BASE}favicon.svg`)).status()) === 200, 'the favicon is linked and served');
    await context.close();
  }

  // ------------------------------------------------------------ 9. accounts: sign up, cookie, log out, log in, wrong password
  {
    const { context, page, problems } = await newPage(browser, { route: 'signup' });
    const email = `e2e-${Date.now()}@example.com`;
    const password = 'Correct-horse-battery-1';
    await shot(page, '12-signup');
    await page.getByLabel('Full Name').fill('E2E Tester');
    await page.getByLabel('Email address').fill(email);
    await page.getByLabel('Password', { exact: true }).fill(password);
    await page.getByLabel('Confirm Password', { exact: true }).fill(password);
    await page.getByLabel(/I have read the/).check();
    await page.getByRole('button', { name: 'Sign Up' }).click();
    await bannerWait(page, (b) => b.getByText(/Hi, E2E/));
    check(page.url().endsWith('#/assistant'), 'signing up logs in and opens the assistant');
    const cookie = (await context.cookies()).find((c) => c.name === 'ha_session');
    check(Boolean(cookie) && cookie.httpOnly === true && (ENGINE === 'webkit' || cookie.sameSite === 'Lax') && cookie.path === '/', 'the login cookie is HttpOnly and SameSite=Lax' + (ENGINE === 'webkit' ? ' (HttpOnly checked here; Playwright WebKit misreports SameSite, the Set-Cookie header is checked by the server tests)' : ''));
    check(!(await page.evaluate(() => document.cookie)).includes('ha_session'), 'page scripts cannot read the login cookie');
    check(!(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).includes(password), 'the password is not kept in the browser');

    await page.reload();
    await bannerWait(page, (b) => b.getByText(/Hi, E2E/));
    check(true, 'the login survives a reload');
    await (await banner(page)).getByRole('button', { name: /Log out/ }).click();
    await bannerWait(page, (b) => b.getByRole('link', { name: 'Log in' }));
    await page.reload();
    await bannerWait(page, (b) => b.getByRole('link', { name: 'Sign up' }));
    check(true, 'after logging out a reload stays logged out');

    await page.goto(`${BASE}#/login`);
    await page.getByLabel('Email address').fill(email);
    await page.getByLabel('Password', { exact: true }).fill('Wrong-password-123');
    await page.getByRole('button', { name: 'Login' }).click();
    await page.getByRole('alert').filter({ hasText: /don't match/ }).waitFor();
    await shot(page, '13-login-error');
    check(true, 'a wrong password is refused without saying which part was wrong');
    await page.getByLabel('Password', { exact: true }).fill(password);
    await page.getByRole('button', { name: 'Login' }).click();
    await bannerWait(page, (b) => b.getByText(/Hi, E2E/));
    check(true, 'logging in again with the right password works');

    await (await banner(page)).getByRole('button', { name: /Log out/ }).click();
    await bannerWait(page, (b) => b.getByRole('link', { name: 'Log in' })); // the logout has finished (it then goes home)
    await page.goto(`${BASE}#/login`);
    check((await page.getByRole('button', { name: /google|github/i }).count()) === 0 && !/google|github|continue with/i.test(await page.getByRole('main').innerText()), 'the login page has no Google or GitHub option');
    await page.goto(`${BASE}#/signup`);
    check((await page.getByRole('button', { name: /google|github/i }).count()) === 0 && !/google|github|or sign up with/i.test(await page.getByRole('main').innerText()), 'the sign-up page has no Google or GitHub option');
    await shot(page, '14-login');
    const unexpected = problems.filter((p) => !/status of 401/.test(p)); // the browser notes the wrong-password request above: expected
    check(unexpected.length === 0, `no console errors on the account pages ${unexpected.join(' | ')}`);
    await context.close();
  }

  // ------------------------------------------------------------ 9b. light and dark mode: the toggle, the saved choice, the system setting, readable text on every page
  {
    const themeOf = (page) => page.evaluate(() => document.documentElement.getAttribute('data-theme'));
    const toggleOf = (page) => page.getByRole('banner').getByRole('button', { name: /Switch to (light|dark) mode/ });
    const bodyColours = (page) => page.evaluate(() => ({ bg: getComputedStyle(document.body).backgroundColor, fg: getComputedStyle(document.body).color }));

    // first visit: the system setting decides, with no flash (the theme is set before the page is painted)
    for (const [scheme, expected, bg] of [['dark', 'dark', 'rgb(11, 17, 32)'], ['light', 'light', 'rgb(248, 250, 252)']]) {
      const context = await browser.newContext({ ...(DEVICE ?? {}), locale: 'en-IN', ...(DEVICE ? {} : { viewport: { width: 1280, height: 900 } }), colorScheme: scheme });
      const page = await context.newPage();
      await page.addInitScript(() => {
        window.__themeAtFirstScript = document.documentElement.getAttribute('data-theme'); // runs before the page's own scripts
      });
      await page.goto(BASE);
      await page.getByRole('heading', { level: 1 }).waitFor();
      check((await themeOf(page)) === expected, `first visit with a ${scheme} system: the ${expected} theme is used`);
      check((await bodyColours(page)).bg === bg, `first visit, ${scheme}: the page background is ${bg}`);
      check(!(await page.evaluate(() => localStorage.getItem('healthassist.theme'))), `first visit, ${scheme}: nothing is saved until the toggle is used`);
      await context.close();
    }

    // the toggle, the saved choice, a reload and a trip through other pages
    const context = await browser.newContext({ ...(DEVICE ?? {}), locale: 'en-IN', ...(DEVICE ? {} : { viewport: { width: 1280, height: 900 } }), colorScheme: 'light' });
    const page = await context.newPage();
    const problems = [];
    page.on('pageerror', (e) => problems.push(`page error: ${e.message}`));
    page.on('console', (m) => m.type() === 'error' && problems.push(`console error: ${m.text()}`));
    await page.goto(BASE);
    await page.getByRole('heading', { level: 1 }).waitFor();
    check((await toggleOf(page).getAttribute('aria-label')) === 'Switch to dark mode', 'light mode: the button offers dark mode and shows a sun');
    await toggleOf(page).click();
    check((await themeOf(page)) === 'dark', 'pressing the toggle switches to dark mode at once');
    await page.waitForTimeout(450); // the colours fade over 0.18 s: read them after it
    check((await bodyColours(page)).bg === 'rgb(11, 17, 32)', 'the dark background is drawn after the short fade');
    check((await toggleOf(page).getAttribute('aria-label')) === 'Switch to light mode', 'dark mode: the button offers light mode and shows a moon');
    check((await page.evaluate(() => localStorage.getItem('healthassist.theme'))) === 'dark', 'the choice is saved in localStorage');
    for (const route of ['assistant', 'emergency', 'hospitals', 'ambulance', 'login', 'terms']) {
      await page.goto(`${BASE}#/${route}`);
      await page.getByRole('heading', { level: 1 }).waitFor();
      check((await themeOf(page)) === 'dark', `the dark theme is still on after opening #/${route}`);
    }
    await page.reload();
    await page.getByRole('heading', { level: 1 }).waitFor();
    check((await themeOf(page)) === 'dark', 'the choice survives a reload');
    await toggleOf(page).click();
    await page.reload();
    await page.getByRole('heading', { level: 1 }).waitFor();
    check((await themeOf(page)) === 'light', 'switching back to light also survives a reload');
    // a saved choice beats the system setting: the system says light here, the saved choice says dark
    await page.evaluate(() => localStorage.setItem('healthassist.theme', 'dark'));
    await page.reload();
    await page.getByRole('heading', { level: 1 }).waitFor();
    check((await themeOf(page)) === 'dark', 'a saved choice wins over the system setting');
    await page.evaluate(() => localStorage.removeItem('healthassist.theme'));

    // readable text: every visible piece of text, on every page, in both themes, against the colour actually behind it
    const audit = (page) =>
      page.evaluate(() => {
        const parse = (c) => {
          const m = /rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?\)/.exec(c);
          return m ? { r: +m[1], g: +m[2], b: +m[3], a: m[4] === undefined ? 1 : +m[4] } : null;
        };
        const lum = ({ r, g, b }) => {
          const f = (v) => ((v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
          return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
        };
        const over = (top, under) => ({ r: top.r * top.a + under.r * (1 - top.a), g: top.g * top.a + under.g * (1 - top.a), b: top.b * top.a + under.b * (1 - top.a), a: 1 });
        const backdrop = (el) => {
          const stack = [];
          for (let e = el; e; e = e.parentElement) {
            const c = parse(getComputedStyle(e).backgroundColor);
            if (c && c.a > 0) stack.push(c);
            if (c && c.a === 1) break;
          }
          return stack.reverse().reduce((acc, c) => over(c, acc), { r: 255, g: 255, b: 255, a: 1 });
        };
        const bad = [];
        for (const el of document.querySelectorAll('body *')) {
          const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim().length > 0);
          if (!own) continue;
          const s = getComputedStyle(el);
          const r = el.getBoundingClientRect();
          if (s.visibility === 'hidden' || s.display === 'none' || r.width === 0 || r.height === 0 || el.closest('[hidden], .sr-only, [disabled], :disabled')) continue;
          const fg = parse(s.color);
          if (!fg) continue;
          const bg = backdrop(el);
          const colour = over(fg, bg);
          const ratio = (Math.max(lum(colour), lum(bg)) + 0.05) / (Math.min(lum(colour), lum(bg)) + 0.05);
          const size = parseFloat(s.fontSize);
          const large = size >= 24 || (size >= 18.66 && Number(s.fontWeight) >= 700);
          if (ratio < (large ? 3 : 4.5)) bad.push(`${el.tagName.toLowerCase()}.${String(el.className).split(' ')[0]} "${el.textContent.trim().slice(0, 30)}" ${ratio.toFixed(2)}`);
        }
        return bad;
      });
    const PAGES = ['', 'assistant', 'emergency', 'hospitals', 'ambulance', 'about', 'help', 'privacy', 'terms', 'disclaimer', 'login', 'signup'];
    for (const mode of ['light', 'dark']) {
      await page.evaluate((m) => localStorage.setItem('healthassist.theme', m), mode);
      const failing = [];
      for (const route of PAGES) {
        await page.goto(`${BASE}#/${route}`);
        await page.reload();
        await page.getByRole('heading', { level: 1 }).waitFor();
        if (route === 'hospitals') {
          await page.getByRole('radio', { name: 'Type my location' }).check();
          await page.getByLabel('Your location').fill('560001');
          await page.getByRole('button', { name: 'Find hospitals' }).click();
          await page.getByRole('region', { name: 'Hospitals found' }).waitFor({ timeout: 40_000 });
        }
        if (route === 'emergency' || route === 'ambulance') await page.getByRole('link', { name: /Call 1/ }).first().waitFor({ timeout: 15_000 });
        await page.waitForTimeout(400);
        failing.push(...(await audit(page)).map((x) => `#/${route || ''} ${x}`));
        if (route === 'ambulance') await shot(page, `18-theme-${mode}-ambulance`);
        if (route === 'hospitals') await shot(page, `19-theme-${mode}-hospitals`, { fullPage: true });
      }
      check(failing.length === 0, `${mode} mode: every visible text on ${PAGES.length} pages meets WCAG AA (${failing.length} below) ${failing.slice(0, 4).join(' | ')}`);
    }
    // the emergency panel in both themes: red, visible, and the call button readable
    for (const mode of ['light', 'dark']) {
      await page.evaluate((m) => localStorage.setItem('healthassist.theme', m), mode);
      await page.goto(`${BASE}#/assistant`);
      await page.reload();
      await say(page, 'my father has crushing chest pain and is sweating');
      const alert = page.getByRole('alert').filter({ hasText: 'This may be an emergency' });
      await alert.waitFor({ timeout: 30_000 });
      await page.getByText(/Tell the operator where you are/).waitFor({ timeout: 15_000 }); // the message is re-drawn when the instructions arrive: measure after that
      const style = await alert.evaluate((el) => ({ bg: getComputedStyle(el).backgroundColor, border: getComputedStyle(el).borderTopColor }));
      const call = await alert.getByRole('link', { name: /Call 112/ }).evaluate((el) => ({ bg: getComputedStyle(el).backgroundColor, fg: getComputedStyle(el).color }));
      check(/^rgb\((\d+), (\d+), (\d+)\)$/.test(style.bg) && Number(/rgb\((\d+)/.exec(style.bg)[1]) > Number(/rgb\(\d+, (\d+)/.exec(style.bg)[1]) + 8, `${mode} mode: the emergency panel has a red-tinted background (${style.bg})`);
      check(call.fg === 'rgb(255, 255, 255)' && Number(/rgb\((\d+)/.exec(call.bg)[1]) > 150, `${mode} mode: the call button is a solid red with white text (${call.bg})`);
      await shot(page, `20-theme-${mode}-emergency`);
    }
    await page.evaluate(() => localStorage.removeItem('healthassist.theme'));
    check(problems.length === 0, `no console errors while switching themes ${problems.join(' | ')}`);
    await context.close();
  }

  // ------------------------------------------------------------ 10. a phone: layout, menu, dark mode
  {
    const { context, page, problems } = await newPage(browser, { viewport: { width: 390, height: 844 }, colorScheme: 'dark' });
    await page.getByRole('region', { name: 'What you can do here' }).waitFor();
    await shot(page, '15-phone-dashboard', { fullPage: true });
    check((await overflow(page)) <= 0, `no sideways scrolling on a phone (${await overflow(page)}px)`);
    check(await page.getByRole('navigation', { name: 'Main' }).isHidden(), 'the links are behind the menu button on a phone');
    check(await page.getByRole('banner').getByRole('button', { name: /Switch to (light|dark) mode/ }).isVisible(), 'on a phone the theme toggle is in the navbar without opening the menu');
    await page.getByRole('button', { name: 'Menu' }).click();
    await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: /Hospitals/ }).click();
    await page.getByRole('heading', { level: 1, name: 'Find hospitals' }).waitFor();
    check(await page.getByRole('navigation', { name: 'Main' }).isHidden(), 'choosing a page closes the menu');
    await page.getByRole('radio', { name: 'Type my location' }).check();
    await page.getByLabel('Your location').fill('560001');
    await page.getByRole('button', { name: 'Find hospitals' }).click();
    await page.getByRole('region', { name: 'Hospitals found' }).waitFor({ timeout: 40_000 });
    await shot(page, '16-phone-hospitals', { fullPage: true });
    check((await overflow(page)) <= 0, `no sideways scrolling with results on a phone (${await overflow(page)}px)`);
    await goTo(page, /Emergency/);
    await page.getByRole('heading', { level: 1, name: 'Emergency assistance' }).waitFor();
    check((await overflow(page)) <= 0, `no sideways scrolling on the emergency page on a phone (${await overflow(page)}px)`);
    await designChecks(page, 'phone, emergency page');
    await page.goto(`${BASE}#/login`);
    await page.getByRole('heading', { level: 1, name: 'Welcome Back' }).waitFor();
    await shot(page, '17-phone-login', { fullPage: true });
    check((await overflow(page)) <= 0, `no sideways scrolling on the login page on a phone (${await overflow(page)}px)`);
    await page.getByRole('button', { name: 'Menu' }).click();
    check(await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: /Home/ }).isVisible() && (await page.locator('.auth-links').getByRole('link', { name: 'Sign up' }).isVisible()), 'on a phone the menu also shows Log in and Sign up');
    check(problems.length === 0, `no console errors on the phone ${problems.join(' | ')}`);
    await context.close();
  }
} finally {
  await browser.close();
}

console.log(failures === 0 ? '\nAll end-to-end checks passed.' : `\n${failures} end-to-end check(s) FAILED.`);
console.log(`Screenshots: ${OUT}`);
process.exit(failures === 0 ? 0 : 1);
