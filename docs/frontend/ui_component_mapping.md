# UI component mapping

> **Update, 2026-12-02.** The Recommendations and Availability features (hospital ordering, doctor and appointment availability and their pages, routes and database) were removed, and the hospital search now takes a typed location (an area, a city or a PIN code) instead of typed coordinates. The Phase 9 and Phase 10 documents were deleted. What this page says about those features is history.

The site is plain HTML, CSS and JavaScript (ES modules, no framework, no build step). Pages and components are functions that return `{ el, destroy }` or an element, built with the small `h()` helper in `frontend/js/dom.js`. Everything that comes from the server is added as text, never as HTML.

## 1. Pages (`frontend/js/pages/`)

| Route (hash) | File | What it shows | Endpoints |
|---|---|---|---|
| `#/` | `home.js` | dashboard: welcome, emergency numbers, nine feature tiles | none beyond the status and login checks every page shares |
| `#/assistant` | `assistantPage.js` | chat | assistant, emergency assistance |
| `#/emergency` | `emergencyPage.js` | numbers with sources, message check, nearest hospitals, ambulance summary | contacts, assistance, nearby-hospitals, ambulance status |
| `#/hospitals` | `hospitalsPage.js` | hospital discovery; a folded "other places" panel (first-build live lookup) | hospitals nearby |
| `#/hospital?id=` | `hospitalDetailPage.js` | one record, plus services, doctors and appointments | hospital, availability, doctors, appointments |
| `#/recommend` | `recommendPage.js` | explained ordering | recommend |
| `#/doctors`, `#/appointments` (`?hospital=`) | `availabilityPages.js` | hospital picker, then doctors or appointments | search, doctors, doctor availability, appointments |
| `#/ambulance` | `ambulancePage.js` | the ambulance number to call, with its source, date and limit | ambulance status |
| `#/about`, `#/help`, `#/privacy`, `#/terms`, `#/disclaimer` | `info.js` | text pages | none |
| `#/login`, `#/signup` | `authPages.js` | optional e-mail and password accounts (no Google or GitHub sign-in) | auth |

Navigation (`components/siteHeader.js`): Home, AI Assistant, Emergency, Hospitals, Recommendations, Availability (doctors and appointments), Ambulance. About, Help, Privacy policy, Terms and conditions and Disclaimer are in the footer. There is no call button and no pop-up in the navbar; the numbers are in the footer of every page.

## 2. Components (`frontend/js/components/`)

| File | Provides | Used by |
|---|---|---|
| `ui.js` | `pageHead`, `notice`, `tag`, `loading`, `emptyState`, `errorState`, `facts`, `section`, `field`, `matchTag`, `verificationTag` | every page |
| `emergencyParts.js` | `contactsOf`, `callButtons`, `contactSources`, `ambulanceLimitsList` | chat, dashboard, Emergency, Ambulance |
| `emergency.js` | region menu, `dialButtons` (built-in numbers) | pages with a region menu, error states |
| `assistantMessage.js` | one chat message: category, emergency panel, unchecked panel, understood, experimental category, sources, warnings, next step | assistant page |
| `replyParts.js` | citation-aware text, `sourceList`, `sourceDate` | assistantMessage |
| `locationForm.js` | where to search from (browser location on a button press, PIN code, coordinates) and radius | Emergency, Hospitals, Recommendations |
| `hospitalCard.js` | one hospital (Phase 8 and Phase 11 shapes) | hospitalResults |
| `hospitalResults.js` | list, summary, notes, attribution, optional map | Emergency, Hospitals |
| `recommendationCard.js` | one ordered hospital with reasons and limitations; availability and match tags | Recommendations |
| `availabilityViews.js` | services, doctors, doctor availability, appointments views, `recordTag` | Hospital details, Doctors, Appointments |
| `hospitalPicker.js` | search by name or city | Doctors, Appointments |
| `composer.js`, `chrome.js` | message box; status banner and welcome | assistant page |
| `facilityList.js`, `flowView.js`, `nearbyPanel.js`, `nearbyMap.js` | first-build live "other places" lookup and the Leaflet map (the map is loaded only when asked for) | Hospitals page |
| `siteHeader.js`, `siteFooter.js` | navbar (with the theme toggle), footer | all pages |
| `state/theme.js`, `theme-init.js` | the light and dark theme (see section 6) | all pages |

State (`frontend/js/state/`): `assistant.js` (the conversation and the server's session id, in memory only), `health.js` (polls `/api/health`), `region.js` (the one value kept in the browser), `auth.js`.

## 3. The words every page uses for what a record says

| Word | Meaning | Where it appears |
|---|---|---|
| Matched | the requested specialty, type or service is explicitly recorded | recommendation cards |
| Not listed | the source lists other specialties but not this one | recommendation cards |
| Different | the recorded hospital type differs from the preference | recommendation cards |
| Unknown | nothing is recorded; never shown as "no" | recommendation cards, availability |
| Confirmed available / Confirmed unavailable | only a verified, current record can say this | availability tags |
| Unverified | the record has not been verified (every hospital record) | all hospital cards |
| Verified and current / Verified, now expired | availability records | doctors, appointments, ambulance providers |

## 4. Design rules (checked by tests and by the browser test)

Flat colours, one border style, corner radius 4 to 16 px on controls and 20 px at most anywhere. No gradients, no purple, no pill-shaped buttons or tags, no emoji, no em or en dashes in the visible text. The only motion is the loading spinner and the typing dots; nothing moves with the scroll or the cursor. No counters, reviews, testimonials, stock photos or "made with" tag. The two dark and light themes use the same colour tokens (`:root` in `css/styles.css`). Layout: a single column up to 820 px for working pages, 1180 px for the dashboard; the menu folds into a button below 1200 px; no sideways scrolling at 390 px.

## 5. Accessibility

One `main` landmark, a skip link, one `h1` per page that receives focus after a page change, labelled form controls (a label tied to each input, hints tied with `aria-describedby`), `role="alert"` on warnings and errors, `role="status"` on loading, `aria-current="page"` in the navbar, `aria-live` on result areas, a visible focus ring, text that does not rely on colour alone (every tag says its meaning), and `prefers-reduced-motion` respected.

## 6. Light and dark mode

**Mechanism.** `<html data-theme="light|dark">`. The light tokens are `:root` in `css/styles.css`; the dark tokens are `:root[data-theme='dark']`. Every colour in the file is one of these tokens (a backend test fails if a colour literal appears anywhere else, apart from the white outline of a map pin). Components never mention a theme; a colour is changed in one place.

**Before the first paint.** `frontend/js/theme-init.js` is a small plain script in `<head>`, before the stylesheet, so the page never flashes the wrong theme. It reads the saved choice from `localStorage` (key `healthassist.theme`), else the system setting (`prefers-color-scheme`), else light, and every storage access is guarded (blocked storage still works for the visit). It is a file of this site, so the content-security-policy (no inline script) allows it.

**The toggle.** `frontend/js/state/theme.js` keeps the theme in step with the navbar button (`components/siteHeader.js`): the button shows a **sun in light mode and a moon in dark mode**, its label says what pressing it does ("Switch to dark mode" / "Switch to light mode"), pressing switches at once and saves the choice, and a short 0.18 s colour fade is added for a moment (never on load; none with reduced motion). With no saved choice the page follows the system setting live; once a choice is saved the system no longer overrides it. The toggle is in the navbar on every page, including login and sign up, and stays visible beside the menu button on a phone. The browser-bar colour (`theme-color`) follows the theme.

**Palette** (tokens; contrast checked in both themes by `npm run contrast` and in the browser).

| Token | Light | Dark |
|---|---|---|
| `--bg` | `#f8fafc` | `#0b1120` |
| `--surface` (cards, inputs) | `#ffffff` | `#111c30` |
| `--surface-2` | `#f1f5f9` | `#17243a` |
| `--text` | `#0f172a` | `#f8fafc` |
| `--muted` | `#475569` | `#a8b6cc` |
| `--border` | `#e2e8f0` | `#263750` |
| `--nav-bg` | `#ffffff` | `#0b1120` |
| `--primary` (fills) / `--primary-hover` | `#2563eb` / `#1d4ed8` | `#2563eb` / `#1d4ed8` |
| `--link` (blue used as text) | `#1d4ed8` | `#7db0ff` |
| `--accent` (teal, icons and borders) / `--accent-2` (sky) | `#14b8a6` / `#0ea5e9` | `#2dd4bf` / `#38bdf8` |
| meaning | success green, caution amber, emergency red, information blue | the same, lighter text on dark tints |

Two refinements of the requested palette: the primary blue `#2563eb` is used for fills (white text on it measures 5.2:1) but not for small text on the dark background (4.1:1), so blue text uses a separate `--link` token; and the teal accent is never used for small text.

**Shape.** One radius scale (`--radius` 12 px for cards, `--radius-sm` 8 px for controls, no pill shapes), two soft shadows (`--shadow-sm`, `--shadow`), a navbar with a hairline border and a clear current-page state, and no gradients.
