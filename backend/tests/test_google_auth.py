"""Google sign-in: real RS256 verification against a test key (Google's key fetch is replaced)."""
import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core import google
from app.core.config import settings

CLIENT_ID = "test-client.apps.googleusercontent.com"
_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def google_configured(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", CLIENT_ID)
    jwks = SimpleNamespace(get_signing_key_from_jwt=lambda token: SimpleNamespace(key=_key.public_key()))
    monkeypatch.setattr(google, "_jwks", lambda: jwks)


def token(sub="g-123", email="farmer@example.com", verified=True, aud=CLIENT_ID, iss="https://accounts.google.com",
          exp_in=600, key=_key, name="Ravi Kumar"):
    now = int(time.time())
    claims = {"sub": sub, "email": email, "email_verified": verified, "aud": aud, "iss": iss, "iat": now,
              "exp": now + exp_in, "name": name}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test"})


def post(client, cred, roles=None):
    return client.post("/api/v1/auth/google", json={"credential": cred, "roles": roles})


def test_providers_exposes_only_public_client_id(client):
    assert client.get("/api/v1/auth/providers").json() == {"google_client_id": CLIENT_ID}


def test_new_google_user_must_choose_roles_then_is_created(client):
    r = post(client, token())
    assert r.status_code == 409 and r.json()["code"] == "registration_required"
    r = post(client, token(), roles=["farm_owner"])
    assert r.status_code == 200
    u = r.json()["user"]
    assert u["roles"] == ["farm_owner"] and u["full_name"] == "Ravi Kumar"
    assert u["email_verified_at"] and u["has_password"] is False and u["google_linked"] is True
    # Second time: plain sign-in, roles not needed, same account
    r2 = post(client, token())
    assert r2.status_code == 200 and r2.json()["user"]["id"] == u["id"]


def test_google_links_existing_email_account(client, api):
    _, data = api.register(email="farmer@example.com")
    r = post(client, token(email="FARMER@example.com"))
    assert r.status_code == 200 and r.json()["user"]["id"] == data["user"]["id"]
    assert r.json()["user"]["google_linked"] is True and r.json()["user"]["has_password"] is True
    # Password login still works for the linked account
    assert client.post("/api/v1/auth/login", json={"identifier": "farmer@example.com", "password": "secret123"}).status_code == 200


def test_email_linked_to_other_google_account_is_refused(client):
    post(client, token(sub="g-1"), roles=["buyer"])
    r = post(client, token(sub="g-2"))
    assert r.status_code == 409


@pytest.mark.parametrize("bad", [
    token(aud="someone-elses-client"),
    token(iss="https://evil.example.com"),
    token(exp_in=-3600),
    token(key=_other_key),          # signature by a key Google never published
    token(verified=False),
    "not-a-jwt-at-all-xxxxxxxxxxxxxxxx",
])
def test_invalid_google_tokens_rejected(client, bad):
    r = post(client, bad, roles=["buyer"])
    assert r.status_code == 401


def test_not_configured_returns_503(client, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    assert client.get("/api/v1/auth/providers").json() == {"google_client_id": None}
    assert post(client, token(), roles=["buyer"]).status_code == 503


def test_google_only_user_cannot_password_login_but_can_set_password(client):
    r = post(client, token(), roles=["buyer"])
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.post("/api/v1/auth/login", json={"identifier": "farmer@example.com", "password": "anything1"}).status_code == 401
    assert client.post("/api/v1/auth/change-password", json={"new_password": "newpass123"}, headers=h).status_code == 204
    assert client.post("/api/v1/auth/login", json={"identifier": "farmer@example.com", "password": "newpass123"}).status_code == 200
    # Now that a password exists, changing it requires the current one
    assert client.post("/api/v1/auth/change-password", json={"new_password": "other12345"}, headers=h).status_code == 400


def test_deactivated_google_user_refused(client, db):
    from sqlalchemy import update
    from app.models import User
    post(client, token(), roles=["buyer"])
    db.execute(update(User).where(User.google_sub == "g-123").values(is_active=False))
    db.commit()
    assert post(client, token()).status_code == 401
