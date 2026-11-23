"""Beheeropdrachten:

    python -m webapp serve [--host 0.0.0.0] [--port 8000]   webapp starten
    python -m webapp worker                                  worker voor audits en pre-flight
    python -m webapp create-user <naam> [--admin] [--sso-only] [--name "Volledige naam"]
    python -m webapp reset-password <naam>
    python -m webapp demo                                    voorbeeldklant met twee audits (zonder tenant)
"""
from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import func, select

from .db import SessionLocal, User, log_action
from .security import hash_password


def _ask_password() -> str:
    pw = getpass.getpass("Wachtwoord (min. 12 tekens): ")
    if pw != getpass.getpass("Nogmaals: "):
        raise SystemExit("Wachtwoorden komen niet overeen")
    return pw


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="webapp")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    sub.add_parser("worker")
    sub.add_parser("demo")
    cu = sub.add_parser("create-user")
    cu.add_argument("username")
    cu.add_argument("--name", default="")
    cu.add_argument("--admin", action="store_true")
    cu.add_argument("--sso-only", action="store_true", help="geen wachtwoord; alleen inloggen met Microsoft")
    rp = sub.add_parser("reset-password")
    rp.add_argument("username")
    a = ap.parse_args(argv)

    if a.cmd == "serve":
        import uvicorn
        uvicorn.run("webapp.main:app", host=a.host, port=a.port, proxy_headers=True, forwarded_allow_ips="*")
    elif a.cmd == "demo":
        from .demo import load_demo
        for line in load_demo():
            print(line)
    elif a.cmd == "worker":
        from .jobs import worker_loop
        worker_loop()
    elif a.cmd in ("create-user", "reset-password"):
        db = SessionLocal()
        u = db.scalars(select(User).where(func.lower(User.username) == a.username.lower())).first()
        if a.cmd == "create-user":
            if u:
                print("Gebruiker bestaat al", file=sys.stderr)
                return 1
            pw = None if a.sso_only else hash_password(_ask_password())
            db.add(User(username=a.username.lower(), display_name=a.name, password_hash=pw, is_admin=a.admin))
            log_action(db, "cli", "user.created", a.username)
        else:
            if not u:
                print("Gebruiker niet gevonden", file=sys.stderr)
                return 1
            u.password_hash = hash_password(_ask_password())
            log_action(db, "cli", "user.password_reset", a.username)
        db.commit()
        print("Opgeslagen")
    return 0


if __name__ == "__main__":
    sys.exit(main())
