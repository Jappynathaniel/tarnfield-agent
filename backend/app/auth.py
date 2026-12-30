"""Demo sign-in: fixed test accounts, one password from the environment, signed tokens."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from app.config import settings
from app.db import tx

ACCOUNTS = [
    ("assistant@demo", "Asha (assistant)", "assistant"),
    ("uw@demo", "Ben (underwriter, $10M)", "underwriter"),
    ("senior@demo", "Carmen (senior, $50M)", "senior_underwriter"),
    ("cuo@demo", "Dev (Chief Underwriting Officer)", "cuo"),
    ("compliance@demo", "Elena (compliance)", "compliance"),
]


def seed_users(conn) -> None:
    for email, name, role in ACCOUNTS:
        conn.execute("insert into users (email, name, role) values (%s,%s,%s) on conflict (email) do nothing",
                     (email, name, role))


def _sign(body: str) -> str:
    return hmac.new(settings.auth_secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def login(email: str, password: str) -> dict | None:
    if not hmac.compare_digest(password.encode(), settings.demo_password.encode()):
        return None
    with tx() as conn:
        user = conn.execute("select * from users where email=%s", (email.lower(),)).fetchone()
    if not user:
        return None
    body = base64.urlsafe_b64encode(json.dumps({"u": str(user["id"]), "exp": int(time.time()) + 43200}).encode())
    return {"token": f"{body.decode()}.{_sign(body.decode())}", "user": {k: user[k] for k in ("email", "name", "role")}}


def user_for(token: str) -> dict | None:
    body, _, signature = token.partition(".")
    if not hmac.compare_digest(signature.encode(), _sign(body).encode()):
        return None
    claims = json.loads(base64.urlsafe_b64decode(body))
    if claims["exp"] < time.time():
        return None
    with tx() as conn:
        return conn.execute("select * from users where id=%s", (claims["u"],)).fetchone()
