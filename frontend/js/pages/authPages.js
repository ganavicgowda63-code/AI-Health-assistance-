// Log in and Sign up. Accounts are optional: nothing else on the site asks for one, and emergency help never sits behind a login.
// Checks made here (a valid e-mail, a password of at least 8 characters, matching passwords) are only a courtesy so that mistakes show
// at once. The server repeats every check, and it is the server that decides.
import { ApiError } from '../api.js';
import { h } from '../dom.js';
import { icon } from '../icons.js';
import { pluralSeconds } from '../lib/format.js';
import { hrefFor } from '../router.js';

const EMAIL = /^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$/;

function messageFor(err) {
  if (!(err instanceof ApiError)) return 'Something went wrong. Please try again.';
  if (err.kind === 'network' || err.kind === 'timeout') return "Can't reach the server. Check that it is running and try again.";
  if (err.kind === 'rate_limited') return `Too many attempts. Please wait ${pluralSeconds(err.retryAfter ?? 30)} and try again.`;
  if (err.kind === 'invalid' && (!err.message || err.message === 'The request is not valid.')) return 'Please check the form and try again.';
  return err.message || 'Something went wrong. Please try again.';
}

/** An input with an icon inside it, a hidden label for screen readers, and (for passwords) a show/hide button. */
function field({ id, label, type = 'text', iconName, autocomplete, toggle = false, describedBy }) {
  const input = h('input', { id, type, placeholder: label, autocomplete, maxlength: type === 'password' ? '128' : '254', 'aria-describedby': describedBy });
  const children = [h('label', { class: 'sr-only', for: id }, label), h('span', { class: 'field-icon' }, icon(iconName, 20)), input];
  if (toggle) {
    const eye = h('button', { type: 'button', class: 'eye', 'aria-label': `Show ${label.toLowerCase()}`, 'aria-pressed': 'false' }, icon('eyeoff', 20));
    eye.addEventListener('click', () => {
      const show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      eye.setAttribute('aria-pressed', String(show));
      eye.setAttribute('aria-label', `${show ? 'Hide' : 'Show'} ${label.toLowerCase()}`);
      eye.replaceChildren(icon(show ? 'eye' : 'eyeoff', 20));
    });
    children.push(eye);
  }
  return { el: h('div', { class: 'auth-field' }, children), input };
}

function sidePanel({ headline, lead, features }) {
  return h(
    'aside',
    { class: 'auth-side' },
    h('p', { class: 'auth-brand' }, icon('heartpulse', 34), ' HealthAssist ', h('b', {}, 'AI')),
    h('p', { class: 'auth-headline' }, headline),
    h('p', { class: 'auth-lead' }, lead),
    h('div', { class: 'auth-art', 'aria-hidden': 'true' }, h('div', { class: 'art-tile' }, icon('heartpulse', 96))),
    h('ul', { class: 'auth-features' }, features.map((f) => h('li', {}, icon(f.icon, 26), h('span', {}, f.text)))),
  );
}

function cardHead(title, sub) {
  return [
    h('p', { class: 'auth-card-brand' }, icon('heartpulse', 40), h('span', {}, 'HealthAssist AI')),
    h('h1', { id: 'page-title', tabindex: '-1' }, title),
    sub && h('p', { class: 'auth-sub' }, sub),
  ];
}

function errorBox() {
  const el = h('p', { class: 'form-error', role: 'alert', hidden: true });
  return {
    el,
    show(message, input) {
      el.textContent = message;
      el.hidden = false;
      for (const i of el.closest('form')?.querySelectorAll('input') ?? []) i.removeAttribute('aria-invalid');
      if (input) {
        input.setAttribute('aria-invalid', 'true');
        input.focus();
      }
    },
    clear() {
      el.hidden = true;
      el.textContent = '';
    },
  };
}

function submitButton(label) {
  const el = h('button', { type: 'submit', class: 'btn-submit' }, label);
  return {
    el,
    busy(on, busyLabel) {
      el.disabled = on;
      el.textContent = on ? busyLabel : label;
    },
  };
}

/** Someone who is already logged in does not need the form. */
function alreadyIn(ctx, user) {
  return h(
    'div',
    { class: 'auth-shell single' },
    h(
      'div',
      { class: 'auth-card' },
      ...cardHead("You're logged in", `Signed in as ${user.name} (${user.email}).`),
      h('a', { class: 'btn-submit as-link', href: hrefFor('assistant') }, 'Go to the assistant'),
      h(
        'button',
        {
          type: 'button',
          class: 'btn-secondary',
          onclick: () => void ctx.auth.logout(),
        },
        icon('logout', 18),
        ' Log out',
      ),
    ),
  );
}

/** Re-draws the page only when someone logs in or out, never while they are typing. */
function page(ctx, build) {
  const root = h('div', { class: 'auth-page' });
  let shownFor;
  const render = () => {
    const user = ctx.auth.get().user;
    const key = user ? user.id : 0;
    if (key === shownFor) return;
    shownFor = key;
    root.replaceChildren(user ? alreadyIn(ctx, user) : build());
  };
  const unsubscribe = ctx.auth.subscribe(render);
  render();
  return { el: root, destroy: unsubscribe };
}

// ------------------------------------------------------------------ log in
export function loginPage(ctx) {
  return page(ctx, () => {
    const email = field({ id: 'login-email', label: 'Email address', type: 'email', iconName: 'mail', autocomplete: 'email' });
    const password = field({ id: 'login-password', label: 'Password', type: 'password', iconName: 'lock', autocomplete: 'current-password', toggle: true });
    const remember = h('input', { type: 'checkbox', id: 'login-remember' });
    const error = errorBox();
    const submit = submitButton('Login');
    const forgot = h('p', { class: 'form-note', role: 'status', hidden: true }, "Password reset by e-mail isn't set up yet. Ask the person who runs this site to reset it for you.");

    const onSubmit = async (e) => {
      e.preventDefault();
      error.clear();
      const mail = email.input.value.trim();
      if (!EMAIL.test(mail)) return error.show('Enter a valid e-mail address.', email.input);
      if (!password.input.value) return error.show('Enter your password.', password.input);
      submit.busy(true, 'Logging in…');
      try {
        await ctx.auth.login({ email: mail, password: password.input.value, remember: remember.checked });
        window.location.hash = '#/assistant';
      } catch (err) {
        password.input.value = '';
        error.show(messageFor(err), password.input);
      } finally {
        submit.busy(false);
      }
    };

    const form = h(
      'form',
      { class: 'auth-form', novalidate: true, onsubmit: onSubmit },
      error.el,
      email.el,
      password.el,
      h(
        'div',
        { class: 'auth-row' },
        h('label', { class: 'check-inline', for: 'login-remember' }, remember, ' Remember me'),
        h('button', { type: 'button', class: 'link-button', onclick: () => (forgot.hidden = !forgot.hidden) }, 'Forgot Password?'),
      ),
      forgot,
      submit.el,
    );
    return h(
      'div',
      { class: 'auth-shell' },
      sidePanel({
        headline: 'Health answers with sources',
        lead: 'Answers cite WHO, NHS, MedlinePlus and NIH pages. Emergency warning signs are checked first.',
        features: [
          { icon: 'chat', text: 'AI Health Chatbot' },
          { icon: 'alert', text: 'Emergency Detection' },
          { icon: 'pin', text: 'Hospital Locator' },
        ],
      }),
      h(
        'div',
        { class: 'auth-card' },
        ...cardHead('Welcome Back', 'Login to access your health assistant'),
        form,
        h('p', { class: 'auth-switch' }, "Don't have an account? ", h('a', { href: hrefFor('signup') }, 'Sign Up')),
        h('p', { class: 'auth-optional' }, 'An account is optional: the assistant and emergency help work without one.'),
      ),
    );
  });
}

// ------------------------------------------------------------------ sign up
export function signupPage(ctx) {
  return page(ctx, () => {
    const name = field({ id: 'signup-name', label: 'Full Name', iconName: 'person', autocomplete: 'name' });
    const email = field({ id: 'signup-email', label: 'Email address', type: 'email', iconName: 'mail', autocomplete: 'email' });
    const password = field({ id: 'signup-password', label: 'Password', type: 'password', iconName: 'lock', autocomplete: 'new-password', toggle: true, describedBy: 'password-hint' });
    const confirm = field({ id: 'signup-confirm', label: 'Confirm Password', type: 'password', iconName: 'lock', autocomplete: 'new-password', toggle: true });
    const agree = h('input', { type: 'checkbox', id: 'signup-agree' });
    const error = errorBox();
    const submit = submitButton('Sign Up');

    const onSubmit = async (e) => {
      e.preventDefault();
      error.clear();
      const fullName = name.input.value.trim();
      const mail = email.input.value.trim();
      const pass = password.input.value;
      if (!fullName) return error.show('Enter your name.', name.input);
      if (!EMAIL.test(mail)) return error.show('Enter a valid e-mail address.', email.input);
      if (pass.length < 8) return error.show('Use at least 8 characters for your password.', password.input);
      if (pass !== confirm.input.value) return error.show("The two passwords don't match.", confirm.input);
      if (!agree.checked) return error.show('Please confirm that you have read the privacy notice.', agree);
      submit.busy(true, 'Creating your account…');
      try {
        await ctx.auth.register({ name: fullName, email: mail, password: pass });
        window.location.hash = '#/assistant';
      } catch (err) {
        error.show(messageFor(err), err instanceof ApiError && err.kind === 'conflict' ? email.input : password.input);
      } finally {
        submit.busy(false);
      }
    };

    const form = h(
      'form',
      { class: 'auth-form', novalidate: true, onsubmit: onSubmit },
      error.el,
      name.el,
      email.el,
      password.el,
      h('p', { id: 'password-hint', class: 'field-hint' }, 'At least 8 characters. A short sentence you will remember works well.'),
      confirm.el,
      h('label', { class: 'check-inline agree', for: 'signup-agree' }, agree, h('span', {}, ' I have read the ', h('a', { href: hrefFor('privacy') }, 'privacy notice'), '.')),
      submit.el,
    );
    return h(
      'div',
      { class: 'auth-shell' },
      sidePanel({
        headline: 'Create an account',
        lead: 'An account only identifies you. The assistant and the emergency numbers work without one.',
        features: [
          { icon: 'bolt', text: 'Quick Assistance' },
          { icon: 'shieldcheck', text: 'Trusted Information' },
          { icon: 'lock', text: 'Private by Design' },
        ],
      }),
      h(
        'div',
        { class: 'auth-card' },
        ...cardHead('Create Account', 'Get started with your healthcare assistant'),
        form,
        h('p', { class: 'auth-switch' }, 'Already have an account? ', h('a', { href: hrefFor('login') }, 'Login')),
        h('p', { class: 'auth-optional' }, 'An account is optional: the assistant and emergency help work without one.'),
      ),
    );
  });
}
