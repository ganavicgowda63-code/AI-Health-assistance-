// Checks that every text/background colour pair the stylesheet uses meets WCAG AA (4.5:1 for normal text), in both themes.
// It reads the colour variables straight from css/styles.css:  node e2e/check-contrast.mjs
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const css = readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'css', 'styles.css'), 'utf8');

function vars(block) {
  const out = {};
  for (const m of block.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) out[m[1]] = m[2];
  return out;
}
const darkStart = css.indexOf(":root[data-theme='dark']");
const light = vars(css.slice(css.indexOf(':root {'), darkStart));
const dark = { ...light, ...vars(css.slice(darkStart, css.indexOf('}', darkStart))) };

const lum = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a, b) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

// [foreground, background, where it is used]
const PAIRS = [
  ['text', 'bg', 'body text'],
  ['text', 'surface', 'text in cards and bubbles'],
  ['text', 'surface-2', 'text in secondary panels'],
  ['text', 'primary-soft', 'text on a blue-tinted panel'],
  ['text', 'danger-bg', 'text in the emergency box'],
  ['muted', 'bg', 'hints'],
  ['muted', 'surface', 'secondary text'],
  ['muted', 'surface-2', 'secondary text in panels'],
  ['muted', 'primary-soft', 'small print on a blue-tinted panel'],
  ['muted', 'danger-bg', 'small print in the emergency box'],
  ['link', 'bg', 'links'],
  ['link', 'surface', 'links in cards and bubbles'],
  ['link', 'surface-2', 'links in secondary panels'],
  ['link', 'primary-soft', 'icons and links on a blue-tinted panel'],
  ['link', 'bubble-ai', 'links in replies'],
  ['link', 'user-bg', 'your avatar'],
  ['link', 'info-bg', 'links in an information notice'],
  ['on-primary', 'primary', 'primary buttons'],
  ['on-primary', 'primary-hover', 'primary buttons, hovered'],
  ['text', 'user-bg', 'your messages'],
  ['muted', 'user-bg', 'time under your messages'],
  ['text', 'bubble-ai', 'assistant replies'],
  ['muted', 'bubble-ai', 'time and small print in replies'],
  ['on-danger', 'danger-solid', 'emergency call buttons'],
  ['on-danger', 'danger-solid-hover', 'call buttons, hovered'],
  ['danger', 'danger-bg', 'emergency box title'],
  ['danger', 'surface', 'Stop button'],
  ['danger', 'bg', 'over-limit hint'],
  ['warn-text', 'warn-bg', 'warnings and tags'],
  ['ok-text', 'ok-bg', 'confirmed tags'],
  ['info-text', 'info-bg', 'information notices'],
  ['nav-text', 'nav-bg', 'navbar text and the theme toggle'],
  ['nav-muted', 'nav-bg', 'navbar links'],
  ['nav-text', 'nav-hover', 'navbar link, hovered'],
  ['nav-muted', 'nav-hover', 'navbar link, hovered, not yet current'],
  ['nav-active-text', 'nav-active-bg', 'the current page in the navbar'],
  ['accent-text', 'nav-bg', 'theme toggle icon'],
  ['accent-text', 'accent-soft', 'accent text on its tint'],
  ['text', 'nav-bg', 'footer text'],
  ['muted', 'surface', 'footer links and small print'],
];

let bad = 0;
for (const [name, theme] of [['light', light], ['dark', dark]]) {
  for (const [fg, bg, use] of PAIRS) {
    if (!theme[fg] || !theme[bg]) {
      console.log(`MISSING  ${name}: --${fg} or --${bg}`);
      bad += 1;
      continue;
    }
    const r = ratio(theme[fg], theme[bg]);
    const ok = r >= 4.5;
    if (!ok) bad += 1;
    console.log(`${ok ? 'ok  ' : 'FAIL'}  ${name.padEnd(5)} ${r.toFixed(2).padStart(5)}  ${use} (--${fg} on --${bg})`);
  }
}
console.log(bad === 0 ? '\nAll pairs meet WCAG AA.' : `\n${bad} pair(s) below 4.5:1.`);
process.exit(bad === 0 ? 0 : 1);
