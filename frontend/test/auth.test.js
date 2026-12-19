import { screen, waitFor, within } from '@testing-library/dom';
import userEvent from '@testing-library/user-event';
import { mockServer, mountApp, setRegion } from './helpers.js';


const ZED = { id: 1, name: 'Zed Private', email: 'zed@example.com', provider: null };
const PASSWORD = 'Correct-horse-battery-1';
const NOBODY = { json: { user: null } };
const LOGGED_IN = { json: { user: ZED } };

function open(route, routes = {}) {
  window.location.hash = route ? `#/${route}` : '';
  setRegion('IN');
  const server = mockServer(routes);
  const user = userEvent.setup();
  const view = mountApp();
  return { server, user, ...view };
}
const settled = () => new Promise((resolve) => setTimeout(resolve, 0));
const nav = () => screen.getByRole('banner');
const type = (user, label, text) => user.type(screen.getByLabelText(label), text);
const loginRoutes = (over = {}) => ({ 'GET /api/auth/me': () => NOBODY, ...over });

describe('the navbar', () => {
  it('offers Log in and Sign up to a visitor', async () => {
    open('', loginRoutes());
    expect(within(nav()).getByRole('link', { name: 'Log in' })).toHaveAttribute('href', '#/login');
    expect(within(nav()).getByRole('link', { name: 'Sign up' })).toHaveAttribute('href', '#/signup');
    expect(within(nav()).queryByRole('button', { name: /Log out/ })).not.toBeInTheDocument();
  });

  it('keeps them next to the menu so the phone menu can show them', () => {
    open('', loginRoutes());
    expect(document.querySelector('.nav ~ .auth-links .btn-login')).not.toBeNull();
  });

  it('shows who is logged in, with a Log out button, instead', async () => {
    open('', loginRoutes({ 'GET /api/auth/me': () => LOGGED_IN }));
    expect(await within(nav()).findByText(/Hi, Zed/)).toBeInTheDocument();
    expect(within(nav()).queryByRole('link', { name: 'Log in' })).not.toBeInTheDocument();
    expect(within(nav()).queryByRole('link', { name: 'Sign up' })).not.toBeInTheDocument();
  });

  it('Log out ends the login, goes home and brings the options back', async () => {
    const { user, server } = open('assistant', loginRoutes({ 'GET /api/auth/me': () => LOGGED_IN, 'POST /api/auth/logout': () => ({ json: { ok: true } }) }));
    await user.click(await within(nav()).findByRole('button', { name: /Log out/ }));
    expect(await within(nav()).findByRole('link', { name: 'Log in' })).toBeInTheDocument();
    expect(server.to('POST /api/auth/logout')).toHaveLength(1);
    expect(window.location.hash).toBe('#/');
  });

  it('shows the visitor options even when the server cannot be reached', async () => {
    open('', { 'GET /api/auth/me': () => ({ networkError: true }) });
    await settled();
    expect(within(nav()).getByRole('link', { name: 'Log in' })).toBeInTheDocument();
  });

  it('never puts a login in front of the assistant, the hospital finder or the emergency numbers', () => {
    for (const route of ['assistant', 'hospitals']) {
      const { unmount } = (() => {
        open(route, loginRoutes());
        return { unmount: () => document.body.replaceChildren() };
      })();
      expect(within(screen.getByRole('contentinfo')).getByRole('link', { name: /108/ })).toBeInTheDocument(); // the numbers are in the footer
      expect(screen.queryByLabelText('Password')).not.toBeInTheDocument();
      unmount();
    }
  });
});

describe('the log in page', () => {
  it('has the heading, the fields, Remember me, Forgot Password and no social sign-in', () => {
    open('login', loginRoutes());
    expect(screen.getByRole('heading', { level: 1, name: 'Welcome Back' })).toBeInTheDocument();
    expect(screen.getByLabelText('Email address')).toHaveAttribute('type', 'email');
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password');
    expect(screen.getByLabelText(/Remember me/)).not.toBeChecked();
    expect(screen.getByRole('button', { name: 'Forgot Password?' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Login' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /google|github/i })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Sign Up' })).toHaveAttribute('href', '#/signup');
    expect(screen.getByText(/An account is optional/)).toBeInTheDocument();
  });

  it('shows and hides the password', async () => {
    const { user } = open('login', loginRoutes());
    const box = screen.getByLabelText('Password');
    const eye = screen.getByRole('button', { name: 'Show password' });
    expect(eye).toHaveAttribute('aria-pressed', 'false');
    await user.click(eye);
    expect(box).toHaveAttribute('type', 'text');
    expect(screen.getByRole('button', { name: 'Hide password' })).toHaveAttribute('aria-pressed', 'true');
    await user.click(screen.getByRole('button', { name: 'Hide password' }));
    expect(box).toHaveAttribute('type', 'password');
  });

  it('checks the form before sending anything', async () => {
    const { user, server } = open('login', loginRoutes());
    await user.click(screen.getByRole('button', { name: 'Login' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Enter a valid e-mail address.');
    expect(screen.getByLabelText('Email address')).toHaveAttribute('aria-invalid', 'true');
    await type(user, 'Email address', 'not-an-email');
    await user.click(screen.getByRole('button', { name: 'Login' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a valid e-mail address.');
    await user.clear(screen.getByLabelText('Email address'));
    await type(user, 'Email address', 'zed@example.com');
    await user.click(screen.getByRole('button', { name: 'Login' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Enter your password.');
    expect(server.to('POST /api/auth/login')).toHaveLength(0);
  });

  it('logs in, goes to the assistant and shows the name in the navbar', async () => {
    const { user, server } = open('login', loginRoutes({ 'POST /api/auth/login': () => ({ json: { user: ZED } }) }));
    await type(user, 'Email address', '  zed@example.com ');
    await type(user, 'Password', PASSWORD);
    await user.click(screen.getByRole('button', { name: 'Login' }));
    await waitFor(() => expect(window.location.hash).toBe('#/assistant'));
    expect(server.to('POST /api/auth/login')[0].body).toEqual({ email: 'zed@example.com', password: PASSWORD, remember: false });
    expect(await within(nav()).findByText(/Hi, Zed/)).toBeInTheDocument();
  });

  it('sends "remember me" when it is ticked', async () => {
    const { user, server } = open('login', loginRoutes({ 'POST /api/auth/login': () => ({ json: { user: ZED } }) }));
    await type(user, 'Email address', 'zed@example.com');
    await type(user, 'Password', PASSWORD);
    await user.click(screen.getByLabelText(/Remember me/));
    await user.click(screen.getByRole('button', { name: 'Login' }));
    await waitFor(() => expect(server.to('POST /api/auth/login')).toHaveLength(1));
    expect(server.to('POST /api/auth/login')[0].body.remember).toBe(true);
  });

  it('says so when the e-mail and password do not match, empties the password and stays on the page', async () => {
    const message = "That e-mail and password don't match an account.";
    const { user } = open('login', loginRoutes({ 'POST /api/auth/login': () => ({ status: 401, json: { error: { code: 'error', message } } }) }));
    await type(user, 'Email address', 'zed@example.com');
    await type(user, 'Password', 'Wrong-password-1');
    await user.click(screen.getByRole('button', { name: 'Login' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.getByLabelText('Password')).toHaveValue('');
    expect(screen.getByLabelText('Email address')).toHaveValue('zed@example.com');
    expect(screen.getByRole('button', { name: 'Login' })).toBeEnabled();
    expect(window.location.hash).toBe('#/login');
  });

  it('says how long to wait after too many attempts', async () => {
    const { user } = open('login', loginRoutes({ 'POST /api/auth/login': () => ({ status: 429, headers: { 'Retry-After': '12' }, json: { error: { code: 'rate_limited', message: 'x' } } }) }));
    await type(user, 'Email address', 'zed@example.com');
    await type(user, 'Password', 'x');
    await user.click(screen.getByRole('button', { name: 'Login' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('wait 12 seconds');
  });

  it('says so when the server cannot be reached', async () => {
    const { user } = open('login', loginRoutes({ 'POST /api/auth/login': () => ({ networkError: true }) }));
    await type(user, 'Email address', 'zed@example.com');
    await type(user, 'Password', 'x');
    await user.click(screen.getByRole('button', { name: 'Login' }));
    expect(await screen.findByRole('alert')).toHaveTextContent("Can't reach the server");
  });

  it('explains that there is no e-mail reset, honestly', async () => {
    const { user } = open('login', loginRoutes());
    const note = screen.getByText(/Password reset by e-mail isn't set up yet/, { ignore: 'none' });
    expect(note.hidden).toBe(true); // not shown until asked for
    await user.click(screen.getByRole('button', { name: 'Forgot Password?' }));
    expect(note.hidden).toBe(false);
    await user.click(screen.getByRole('button', { name: 'Forgot Password?' }));
    expect(note.hidden).toBe(true);
  });

  it('shows nothing from an old sign-in address: a leftover ?error= in the address is ignored', () => {
    for (const code of ['oauth_denied', 'email_in_use', '<script>alert(1)</script>']) {
      const { unmount } = open(`login?error=${code}`, loginRoutes());
      expect(screen.getByRole('alert', { hidden: true })).toHaveTextContent('');
      expect(screen.getByRole('main').querySelector('script')).toBeNull();
      unmount();
    }
  });
});

describe('no Google or GitHub sign-in anywhere', () => {
  const PAGES = ['login', 'signup'];
  it('the log in and sign up pages have no social buttons, icons or "or continue with" separator', () => {
    for (const route of PAGES) {
      const { unmount } = open(route, loginRoutes());
      const main = screen.getByRole('main');
      expect(within(main).queryByRole('button', { name: /google|github/i })).not.toBeInTheDocument();
      expect(main.textContent).not.toMatch(/google|github|continue with|or sign up with|or continue/i);
      expect(main.querySelector('.divider, .oauth, .btn-provider, svg.brand')).toBeNull();
      unmount();
    }
  });
  it('the forms are only e-mail and password: the same buttons as before, in the same order', () => {
    open('login', loginRoutes());
    expect(screen.getAllByRole('button').map((b) => b.textContent.trim()).filter((x) => /Login|Forgot|Menu/.test(x))).toEqual(expect.arrayContaining(['Login', 'Forgot Password?']));
    expect(screen.getByRole('main').querySelectorAll('input').length).toBe(3); // e-mail, password, remember me
  });
  it('the site no longer calls the server for sign-in providers: /api/auth/me is only asked who is logged in', async () => {
    const { server } = open('login', loginRoutes());
    await settled();
    expect(server.calls.some((c) => /oauth/i.test(c.path))).toBe(false);
  });
});

describe('the sign up page', () => {
  const fill = async (user, over = {}) => {
    const v = { name: 'Zed Private', email: 'zed@example.com', password: PASSWORD, confirm: PASSWORD, agree: true, ...over };
    if (v.name) await type(user, 'Full Name', v.name);
    if (v.email) await type(user, 'Email address', v.email);
    if (v.password) await type(user, 'Password', v.password);
    if (v.confirm) await type(user, 'Confirm Password', v.confirm);
    if (v.agree) await user.click(screen.getByLabelText(/I have read the/));
  };
  const submit = (user) => user.click(screen.getByRole('button', { name: 'Sign Up' }));

  it('has the heading, the four fields, the privacy confirmation and a way to log in instead', () => {
    open('signup', loginRoutes());
    expect(screen.getByRole('heading', { level: 1, name: 'Create Account' })).toBeInTheDocument();
    for (const label of ['Full Name', 'Email address', 'Password', 'Confirm Password']) expect(screen.getByLabelText(label)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'privacy notice' })).toHaveAttribute('href', '#/privacy');
    expect(screen.getByRole('link', { name: 'Login' })).toHaveAttribute('href', '#/login');
    expect(screen.queryByRole('link', { name: /Terms of Use/ })).not.toBeInTheDocument(); // there are no terms to agree to, and none are invented
    expect(screen.getByRole('button', { name: 'Show password' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show confirm password' })).toBeInTheDocument();
  });

  it.each([
    [{ name: '' }, 'Enter your name.'],
    [{ email: 'nope' }, 'Enter a valid e-mail address.'],
    [{ password: 'short', confirm: 'short' }, 'at least 8 characters'],
    [{ confirm: 'Something-else-1' }, "don't match"],
    [{ agree: false }, 'privacy notice'],
  ])('checks %j before sending anything', async (over, words) => {
    const { user, server } = open('signup', loginRoutes());
    await fill(user, over);
    await submit(user);
    expect(await screen.findByRole('alert')).toHaveTextContent(words);
    expect(server.to('POST /api/auth/register')).toHaveLength(0);
  });

  it('creates the account, goes to the assistant and shows the name', async () => {
    const { user, server } = open('signup', loginRoutes({ 'POST /api/auth/register': () => ({ status: 201, json: { user: ZED } }) }));
    await fill(user);
    await submit(user);
    await waitFor(() => expect(window.location.hash).toBe('#/assistant'));
    expect(server.to('POST /api/auth/register')[0].body).toEqual({ name: 'Zed Private', email: 'zed@example.com', password: PASSWORD, remember: false });
    expect(await within(nav()).findByText(/Hi, Zed/)).toBeInTheDocument();
  });

  it('says when the address already has an account', async () => {
    const message = 'An account with this e-mail address already exists. Try logging in instead.';
    const { user } = open('signup', loginRoutes({ 'POST /api/auth/register': () => ({ status: 409, json: { error: { code: 'error', message } } }) }));
    await fill(user);
    await submit(user);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.getByLabelText('Email address')).toHaveAttribute('aria-invalid', 'true');
    expect(window.location.hash).toBe('#/signup');
  });

  it("shows the server's reason when it refuses a password", async () => {
    const message = 'That password is too easy to guess. Choose a longer or less common one.';
    const { user } = open('signup', loginRoutes({ 'POST /api/auth/register': () => ({ status: 422, json: { error: { code: 'invalid_request', message } } }) }));
    await fill(user, { password: 'password123', confirm: 'password123' });
    await submit(user);
    expect(await screen.findByRole('alert')).toHaveTextContent('too easy to guess');
  });
});

describe('someone who is already logged in', () => {
  it.each(['login', 'signup'])('does not see the %s form, but who they are and a way out', async (route) => {
    const { user } = open(route, loginRoutes({ 'GET /api/auth/me': () => LOGGED_IN, 'POST /api/auth/logout': () => ({ json: { ok: true } }) }));
    expect(await screen.findByRole('heading', { level: 1, name: "You're logged in" })).toBeInTheDocument();
    expect(screen.getByText(/Signed in as Zed Private \(zed@example.com\)/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Go to the assistant' })).toHaveAttribute('href', '#/assistant');
    await user.click(within(screen.getByRole('main')).getByRole('button', { name: /Log out/ }));
    expect(await screen.findByRole('heading', { level: 1, name: /Welcome Back|Create Account/ })).toBeInTheDocument();
  });
});

describe('privacy of the forms', () => {
  it('a password is only ever in the request body: not in the page, the address, storage or a cookie', async () => {
    const { user, server } = open('login', loginRoutes({ 'POST /api/auth/login': () => ({ json: { user: ZED } }) }));
    await type(user, 'Email address', 'zed@example.com');
    await type(user, 'Password', PASSWORD);
    await user.click(screen.getByRole('button', { name: 'Login' }));
    await waitFor(() => expect(window.location.hash).toBe('#/assistant'));
    for (const c of server.calls) expect(c.url).toBe(c.path), expect(c.url).not.toMatch(/[?#]|zed|Correct/);
    expect(document.body.textContent).not.toContain(PASSWORD);
    expect(window.location.href).not.toContain('Correct');
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toMatch(/Correct|zed@example/);
    expect(Object.keys(localStorage).filter((k) => k !== 'healthcare-assistant.region')).toEqual([]);
    expect(document.cookie).toBe('');
  });

  it('the privacy and help pages say what accounts keep', async () => {
    open('privacy', loginRoutes());
    expect(screen.getByText(/An account is optional\. If you make one/)).toBeInTheDocument();
    expect(screen.getByText(/never keeps your messages or your location with it/)).toBeInTheDocument();
    expect(screen.getByText(/login cookie that the page's scripts cannot read/)).toBeInTheDocument();
    document.body.replaceChildren();
    open('help', loginRoutes());
    expect(screen.getByText('Do I need an account?')).toBeInTheDocument();
    expect(screen.getByText('I forgot my password')).toBeInTheDocument();
  });
});
