# Accounts: log in and sign up (Phase 11)

> **Update:** sign-in with Google and GitHub was removed. Accounts are **e-mail and password only**. The OAuth routes, the `oauth.py` module, the Google and GitHub client settings and `PUBLIC_URL` (which existed only for OAuth redirects) are gone; the `provider` column of the accounts database is left as it was, so no data was touched. Where this page still describes the two buttons or the OAuth flow, it describes the earlier state.

Code: `backend/app/auth/` (`passwords.py`, `store.py`, `routes.py`), `frontend/js/pages/authPages.js`, `frontend/js/state/auth.js`.
Tests: `backend/tests/test_auth.py` (39), `frontend/test/auth.test.js` (38), and the account steps of `frontend/e2e/smoke.mjs`.

## The rule that comes first

**Accounts are optional.** The assistant, the hospital finder and the emergency numbers never ask for one, and an emergency is never held up
by a login. An account only identifies a person (their name shows in the navbar). It does not store conversations or locations: the chat is
still not saved anywhere, and tests check that no password or message reaches storage, URLs or logs.

## What the person sees

- The navbar shows **Log in** and **Sign up** (inside the menu on a phone), or "Hi, Name" and **Log out** once logged in.
- **Log in** (`#/login`, "Welcome Back"): e-mail, password with show/hide, Remember me, Forgot Password?, Login.
- **Sign up** (`#/signup`, "Create Account"): full name, e-mail, password (at least 8 characters), confirm password, a tick to confirm they have read
  the privacy notice, Sign Up.
- Both pages are laid out like the supplied mock-ups. Differences, on purpose: no doctor photo (an illustration), "Private by Design" instead of
  "Personalized Experience" (nothing is personalised yet, so that would be a false promise), and a "privacy notice" tick instead of "Terms of Use and
  Privacy Policy" (there are no terms, and none were invented).

## How it works

| Piece | Choice and reason |
|---|---|
| Passwords | scrypt (standard library, memory-hard), a fresh random salt each time, constant-time comparison. Never logged, echoed or stored in plain form. Minimum 8, maximum 128 characters; a short list of the most common passwords and "your name or e-mail as a password" are refused. |
| Storage | one SQLite file, by default `%LOCALAPPDATA%\healthcare-assistant\users.sqlite3`: **outside the OneDrive folder on purpose**, so the accounts are not uploaded to the cloud. Set `AUTH_DB` to move it. It is opened at the first login or sign-up, not before. |
| Login session | a random 256-bit token in a cookie; the database keeps only its SHA-256, so a copy of the database cannot log anyone in. 12 hours (cookie ends with the browser), or 30 days with "Remember me". Logging out deletes it on the server. |
| The cookie | `HttpOnly` (page scripts cannot read it: tested in a real browser), `SameSite=Lax` (not sent with requests from other sites), `Secure` automatically on https (or always with `COOKIE_SECURE=1`). |
| Cross-site requests | a POST whose `Origin` is another site is refused (403), on top of `SameSite`. |
| Guessing passwords | 10 attempts per minute per client address, and 8 per 15 minutes per e-mail address (so one account cannot be attacked from many addresses). Answers carry `Retry-After`. |
| What an attacker learns | login says only "that e-mail and password don't match" for a wrong password, an unknown address, and an account that has no password; an unknown address costs the same time as a wrong password. (Sign-up does say when an address already has an account: that is the usual trade for a usable form.) |
| Logs | only `auth=login ok` / `failed` / `register` / `logout` and timing: never an e-mail, name, password, token or provider answer (tested). |
| The browser | the account calls are the only requests that send cookies; chat, nearby and health requests still send none. |

## Looking after accounts

There is no e-mail service, so "Forgot Password?" explains that and asks the person to contact whoever runs the site. That person can:

```powershell
python scripts/tools/manage_users.py list                    # who has an account
python scripts/tools/manage_users.py reset  someone@example.com   # asks for a new password twice
python scripts/tools/manage_users.py delete someone@example.com   # removes the account and every login
```

## Settings (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `AUTH_DB` | `%LOCALAPPDATA%\healthcare-assistant\users.sqlite3` | the accounts file |
| `SESSION_HOURS` / `REMEMBER_DAYS` | 12 / 30 | how long a login lasts without / with "Remember me" |
| `AUTH_RATE_LIMIT_PER_MIN` | 10 | login and sign-up attempts per client address per minute (0 = off) |
| `COOKIE_SECURE` | off | always mark the login cookie Secure (it is automatic on https) |

## API

`POST /api/auth/register` `{name, email, password, remember?}` (201), `POST /api/auth/login` `{email, password, remember?}`, `POST /api/auth/logout`,
`GET /api/auth/me` (always 200: `{user: null | {id, name, email, provider}}`). Errors use the usual `{"error": {"code", "message"}}` shape.

## Limitations

1. **E-mail addresses are not verified** (nothing can send mail), so an address proves nothing.
2. **No password reset by e-mail and no two-factor sign-in.** Reset is done by the person running the site with the script above.
3. **On plain `http://127.0.0.1` the cookie is not `Secure`** (browsers do not allow that on http). That is fine on one machine; a public site needs https.
4. **The rate limits are per server process, in memory** (one worker), like the chat's.
5. **There is no "delete my account" button**, only the script. For a public site that is the first thing to add.
6. **Nothing yet uses the account** beyond showing a name: no saved history, by design. Adding any would need its own privacy decision.
