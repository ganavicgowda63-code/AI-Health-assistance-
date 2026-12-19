"""Look after the accounts of the site, from the computer that runs it (Phase 11).

There is no e-mail service, so "forgot password" cannot send a reset link. The person who runs the site does it here instead:

    python scripts/tools/manage_users.py list                       who has an account (name, e-mail, how they sign in)
    python scripts/tools/manage_users.py reset  someone@example.com asks for a new password twice (it is not shown or kept anywhere else)
    python scripts/tools/manage_users.py delete someone@example.com removes the account and every login of that person

The accounts live in one SQLite file (AUTH_DB in .env, or %LOCALAPPDATA%\\healthcare-assistant\\users.sqlite3). Passwords are hashed and
cannot be read back, only replaced.
"""
import argparse
import getpass
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.app.auth.passwords import hash_password, password_problem  # noqa: E402
from backend.app.auth.store import AuthStore  # noqa: E402
from backend.app.core.config import get_settings  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["list", "reset", "delete"])
    ap.add_argument("email", nargs="?")
    ap.add_argument("--db", help="the accounts file (default: from .env / the usual place)")
    args = ap.parse_args()
    path = Path(args.db) if args.db else get_settings().accounts_path
    if not path.exists():
        print(f"No accounts file at {path} yet: nobody has signed up.")
        return 0
    store = AuthStore(path)

    if args.action == "list":
        for u in store.list_users():
            when = datetime.fromtimestamp(u["created_at"]).strftime("%Y-%m-%d")
            print(f"{u['id']:>3}  {u['email']:<40} {u['name']:<24} {u['provider'] or 'password':<9} {when}")
        print(f"{len(store.list_users())} account(s) in {path}")
        return 0

    if not args.email:
        ap.error(f"'{args.action}' needs an e-mail address")
    email = args.email.strip().lower()
    user = store.by_email(email)
    if user is None:
        print("No account with that e-mail address.")
        return 1

    if args.action == "delete":
        if input(f"Delete the account of {user['name']} <{email}> and all their logins? Type yes: ").strip().lower() != "yes":
            print("Nothing was changed.")
            return 1
        store.delete_user(email)
        print("Deleted.")
        return 0

    if user["provider"]:
        print(f"That person signs in with {user['provider'].title()}: there is no password to reset.")
        return 1
    first = getpass.getpass("New password: ")
    problem = password_problem(first, email=email, name=user["name"])
    if problem:
        print(problem)
        return 1
    if getpass.getpass("Again: ") != first:
        print("The two passwords differ. Nothing was changed.")
        return 1
    store.set_password(email, hash_password(first))
    print("Password changed. Existing logins stay valid until they end; delete the account instead if they must stop now.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
