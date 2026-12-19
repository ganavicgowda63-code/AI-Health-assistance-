// Emergency numbers per region. The table is a copy of the server's (emergency/rules.py), made by scripts/export_frontend_data.py,
// so the page can still say who to call when the API is down. A backend test fails if the copy goes out of date.
import { EMERGENCY_NUMBERS as numbers } from '../data/emergencyNumbers.js';
const TABLE = numbers;
/** e.g. "112 (national emergency) or 108 (ambulance)" */
export function emergencyText(region) {
  return TABLE[region] ?? TABLE.ANY ?? '112';
}
/** The numbers inside that text, each with its label, so every one can be a tap-to-call link. */
export function emergencyEntries(region) {
  const found = [];
  for (const m of emergencyText(region).matchAll(/\b(\d{3,4})\b(?:\s*\(([^)]*)\))?/g)) {
    found.push({ number: m[1] ?? '', label: (m[2] ?? '').trim() });
  }
  return found.filter((e) => e.number !== '');
}
const EU_MEMBERS = new Set('AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE'.split(' '));
/** A first guess for the region from the browser language, e.g. "en-IN" -> IN. The user can change it. */
export function guessRegion(language) {
  const part = (language ?? '').split(/[-_]/)[1]?.toUpperCase() ?? '';
  if (part === 'IN' || part === 'US' || part === 'CA' || part === 'AU')
    return part;
  if (part === 'GB' || part === 'UK')
    return 'GB';
  return EU_MEMBERS.has(part) ? 'EU' : 'ANY';
}
