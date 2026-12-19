// An OpenStreetMap map of the places in the list. Loaded on demand (see facilityList.js): Leaflet is only downloaded when someone
// opens the map. Facility names come from OpenStreetMap and can be edited by anyone, so nothing is ever put into the map as
// HTML: only numbers, and text through the DOM.
import { h } from '../dom.js';

let loading;

/** Leaflet is a file in this site (vendor/leaflet), not a CDN: no third party is contacted just to load the script. */
function loadLeaflet() {
  if (window.L) return Promise.resolve(window.L);
  loading ??= new Promise((resolve, reject) => {
    const css = h('link', { rel: 'stylesheet', href: new URL('../../vendor/leaflet/leaflet.css', import.meta.url).href });
    const script = h('script', { src: new URL('../../vendor/leaflet/leaflet.js', import.meta.url).href });
    script.onload = () => resolve(window.L);
    script.onerror = () => {
      loading = undefined;
      reject(new Error('The map could not be loaded.'));
    };
    document.head.append(css, script);
  });
  return loading;
}

/** Draws the map inside `box`. Returns a function that removes it again. */
export async function mountMap(box, { facilities, origin, originLabel }) {
  const L = await loadLeaflet();
  if (!box.isConnected) return () => undefined; // closed again while Leaflet was loading
  const map = L.map(box, { scrollWheelZoom: false }); // the page scrolls: do not capture the wheel
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors',
  }).addTo(map);

  const points = [];
  facilities.forEach((f, i) => {
    if (!Number.isFinite(f.lat) || !Number.isFinite(f.lon)) return; // a place without coordinates is in the list but cannot be pinned (the number still matches the list)
    L.marker([f.lat, f.lon], {
      title: f.name,
      icon: L.divIcon({ className: 'map-pin', html: `<span>${i + 1}</span>`, iconSize: [30, 30], iconAnchor: [15, 15] }),
    }).addTo(map);
    points.push([f.lat, f.lon]);
  });
  if (origin) {
    const label = document.createElement('span');
    label.textContent = originLabel;
    L.circleMarker([origin.lat, origin.lon], { radius: 9, color: '#ffffff', weight: 3, fillColor: '#2563eb', fillOpacity: 1 }).addTo(map).bindTooltip(label);
    points.push([origin.lat, origin.lon]);
  }
  if (points.length > 0) map.fitBounds(L.latLngBounds(points).pad(0.25), { maxZoom: 16 });
  return () => map.remove();
}
