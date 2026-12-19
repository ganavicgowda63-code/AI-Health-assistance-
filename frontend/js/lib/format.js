// Small pure helpers. The link helpers matter for safety: facility data comes from OpenStreetMap, which anyone can edit.
export function formatDistance(km) {
  if (!Number.isFinite(km) || km < 0)
    return '';
  if (km < 1) {
    const metres = Math.max(10, Math.round(km * 100) * 10); // to the nearest 10 m: more precision than the data has would mislead
    if (metres < 1000)
      return `${metres} m`;
  }
  return `${km < 10 ? km.toFixed(1) : Math.round(km)} km`;
}
/** The URL's normalised form if it is an absolute link with an allowed scheme, otherwise undefined. */
export function safeHref(url, allowed = ['https:', 'http:']) {
  if (!url)
    return undefined;
  try {
    const u = new URL(url); // also strips tabs and newlines inside the scheme ("java\nscript:"), so those cannot slip past
    return allowed.includes(u.protocol) && (u.host !== '' || u.protocol === 'tel:') ? u.href : undefined;
  }
  catch {
    return undefined;
  }
}
/** A phone link, only if it is "tel:" followed by digits (and an optional leading +). */
export function telHref(url) {
  return url && /^tel:\+?\d{3,20}$/.test(url) ? url : undefined;
}
/** A short, readable form of a link for display: host and path, no scheme, decoded, at most `max` characters. */
export function displayUrl(url, max = 52) {
  let shown = url;
  try {
    const u = new URL(url);
    shown = decodeURIComponent(u.host + (u.pathname === '/' ? '' : u.pathname) + u.search);
  }
  catch {
    /* keep the raw text */
  }
  return shown.length > max ? `${shown.slice(0, max - 1)}…` : shown;
}
export function pluralSeconds(n) {
  const s = Math.max(1, Math.round(n));
  return `${s} second${s === 1 ? '' : 's'}`;
}
export function formatSeconds(ms) {
  return ms < 950 ? '<1 s' : `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}
