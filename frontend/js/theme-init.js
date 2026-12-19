// Sets the colour theme before the page is first painted, so there is no flash of the wrong theme.
// It must be a plain (non-module) script in <head>, before the stylesheet; the site's content-security-policy allows it because it is a file of
// this site, not inline code. The saved choice wins; with none saved, the system setting decides. js/state/theme.js takes over from here.
(function () {
  var KEY = 'healthassist.theme';
  var theme = 'light';
  var systemDark = false;
  try {
    systemDark = !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  } catch (e) {
    systemDark = false;
  }
  try {
    var saved = window.localStorage.getItem(KEY);
    theme = saved === 'light' || saved === 'dark' ? saved : systemDark ? 'dark' : 'light';
  } catch (e) {
    theme = systemDark ? 'dark' : 'light'; // storage can be blocked: the system setting still decides
  }
  var root = document.documentElement;
  root.setAttribute('data-theme', theme);
  var meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', theme === 'dark' ? '#0b1120' : '#ffffff');
})();
