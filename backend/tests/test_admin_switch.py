"""Admin "View as role" and "Log in as user": access is only ever narrowed for admins, never widened for anyone
else; support sessions are short-lived and audited; sensitive actions are refused while switched."""
from datetime import timedelta

import jwt
from sqlalchemy import select

from app.api.v1.auth import grant_role
from app.core.config import settings
from app.core.security import utcnow
from app.models import AuditLog, User, UserSession

B = "/api/v1"


def _admin(api, db, name="Ada Admin"):
    h, data = api.register(roles=["buyer"], name=name)
    grant_role(db, db.get(User, data["user"]["id"]), "admin")
    db.commit()
    return h, data["user"]["id"]


def _view(h, role, farm_id=None):
    out = {**h, "X-Ovelo-View-As": role}
    if farm_id is not None:
        out["X-Ovelo-View-Farm"] = str(farm_id)
    return out


def test_header_gives_non_admins_nothing(client, api):
    oh, _ = api.register(roles=["farm_owner"])
    farm = api.farm(oh)
    bh, _ = api.register(roles=["buyer"])
    me = client.get(f"{B}/auth/me", headers=_view(bh, "farm_owner", farm["id"])).json()
    assert me["roles"] == ["buyer"] and me["switch"] is None and me["can_switch"] is False
    assert client.get(f"{B}/farms/{farm['id']}", headers=_view(bh, "farm_owner", farm["id"])).status_code == 404
    assert client.get(f"{B}/admin/overview", headers=_view(bh, "admin")).status_code == 403
    assert client.get(f"{B}/farms", headers=_view(bh, "farm_owner", farm["id"])).json() == []


def test_admin_view_as_gets_only_that_roles_access(client, api, db):
    ah, _ = _admin(api, db)
    oh, _ = api.register(roles=["farm_owner"])
    farm = api.farm(oh)
    other = api.farm(oh, name="Second Farm")
    assert client.get(f"{B}/auth/me", headers=ah).json()["can_switch"] is True

    # buyer preview: buyer roles and permissions only, no admin pages, no farms
    me = client.get(f"{B}/auth/me", headers=_view(ah, "buyer")).json()
    assert me["roles"] == ["buyer"] and me["permissions"] == ["market.buy"]
    assert me["switch"]["mode"] == "view_as" and me["switch"]["role"] == "buyer"
    assert client.get(f"{B}/admin/overview", headers=_view(ah, "buyer")).status_code == 403
    assert client.get(f"{B}/farms", headers=_view(ah, "buyer")).json() == []
    assert client.get(f"{B}/buyer/dashboard", headers=_view(ah, "buyer")).status_code == 200

    # worker preview on a picked farm: worker caps on that farm only, no finance
    wv = _view(ah, "worker", farm["id"])
    farms = client.get(f"{B}/farms", headers=wv).json()
    assert [f["id"] for f in farms] == [farm["id"]] and farms[0]["my_role"] == "worker"
    assert client.get(f"{B}/farms/{other['id']}", headers=wv).status_code == 404
    assert client.get(f"{B}/farms/{farm['id']}/expenses", headers=wv).status_code == 403
    assert client.get(f"{B}/farms/{farm['id']}/expenses", headers=_view(ah, "farm_owner", farm["id"])).status_code == 200
    dash = client.get(f"{B}/dashboard/worker", headers=wv)
    assert dash.status_code == 200 and dash.json()["farm"]["id"] == farm["id"]
    # preview can't record worker actions (it would create a worker profile for the admin)
    r = client.post(f"{B}/farms/{farm['id']}/attendance/me/check-in", headers=wv, json={})
    assert r.status_code == 403 and "Preview mode" in r.text

    # owner preview: owner caps on the picked farm
    owner_view = client.get(f"{B}/farms", headers=_view(ah, "farm_owner", farm["id"])).json()
    assert owner_view[0]["my_role"] == "owner"
    # "no farm" option: an empty, onboarding state
    assert client.get(f"{B}/farms", headers=_view(ah, "farm_owner")).json() == []

    # admin itself or an unknown role is ignored: back to the full admin
    assert client.get(f"{B}/auth/me", headers=_view(ah, "admin")).json()["switch"] is None
    assert client.get(f"{B}/auth/me", headers=_view(ah, "wizard")).json()["switch"] is None


def test_switched_writes_are_audited_and_sensitive_actions_blocked(client, api, db):
    ah, admin_id = _admin(api, db)
    bv = _view(ah, "buyer")
    r = client.post(f"{B}/buyer/addresses", headers=bv, json={"label": "Test", "line1": "1 Road"})
    assert r.status_code == 201
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "admin.switched_write")).all()
    assert len(rows) == 1 and rows[0].user_id == admin_id
    assert rows[0].after["effective_role"] == "buyer" and rows[0].after["path"] == "/api/v1/buyer/addresses"
    assert rows[0].after["mode"] == "view_as" and rows[0].after["status"] == 201
    # reads are not logged as writes
    client.get(f"{B}/buyer/addresses", headers=bv)
    assert len(db.scalars(select(AuditLog).where(AuditLog.action == "admin.switched_write")).all()) == 1

    assert client.post(f"{B}/auth/change-password", headers=bv,
                       json={"current_password": "secret123", "new_password": "another-secret-1"}).status_code == 403
    assert client.patch(f"{B}/auth/me", headers=bv, json={"email": "new@example.com"}).status_code == 403
    assert client.patch(f"{B}/auth/me", headers=bv, json={"full_name": "Ada A"}).status_code == 200
    assert client.post(f"{B}/auth/me/roles", headers=bv, json={"role": "seller"}).status_code == 403
    # still an admin underneath, and the real admin's own changes work normally
    assert "admin" in client.get(f"{B}/auth/me", headers=ah).json()["roles"]
    assert client.post(f"{B}/auth/change-password", headers=ah,
                       json={"current_password": "secret123", "new_password": "another-secret-1"}).status_code == 204


def test_log_in_as_user(client, api, db):
    ah, admin_id = _admin(api, db)
    bh, buyer = api.register(roles=["buyer"], name="Bina Buyer")
    target = buyer["user"]["id"]
    _, other_admin = _admin(api, db, name="Other Admin")

    assert client.post(f"{B}/admin/impersonate/{other_admin}", headers=ah, json={}).status_code == 403
    assert client.post(f"{B}/admin/impersonate/{target}", headers=bh, json={}).status_code == 403  # not an admin
    r = client.post(f"{B}/admin/impersonate/{target}", headers=ah, json={"reason": "Checking cart bug #12"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "refresh_token" not in body and body["expires_in"] == settings.IMPERSONATION_MINUTES * 60
    claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    assert claims["sub"] == str(target) and claims["imp"] == admin_id
    assert claims["exp"] - claims["iat"] == settings.IMPERSONATION_MINUTES * 60
    ih = {"Authorization": f"Bearer {body['access_token']}"}

    me = client.get(f"{B}/auth/me", headers=ih).json()
    assert me["id"] == target and me["switch"]["mode"] == "impersonate"
    assert me["switch"]["real_admin_id"] == admin_id and me["can_switch"] is False
    # acting as the user: their data, not admin powers; the view-as header is ignored here
    assert client.get(f"{B}/admin/overview", headers=ih).status_code == 403
    assert client.get(f"{B}/auth/me", headers={**ih, "X-Ovelo-View-As": "seller"}).json()["roles"] == ["buyer"]
    assert client.post(f"{B}/buyer/addresses", headers=ih, json={"label": "Shop", "line1": "2 Road"}).status_code == 201
    w = db.scalars(select(AuditLog).where(AuditLog.action == "admin.switched_write")).all()
    assert w[-1].user_id == admin_id and w[-1].after["effective_user_id"] == target and w[-1].after["mode"] == "impersonate"
    # blocked while logged in as the user
    assert client.post(f"{B}/auth/change-password", headers=ih,
                       json={"current_password": "secret123", "new_password": "hijack-pass-1"}).status_code == 403
    assert client.patch(f"{B}/auth/me", headers=ih, json={"phone": "+919876543210"}).status_code == 403

    start = db.scalar(select(AuditLog).where(AuditLog.action == "admin.impersonate.start"))
    assert start.user_id == admin_id and start.after["reason"] == "Checking cart bug #12"
    hist = client.get(f"{B}/admin/switch-sessions", headers=ah).json()
    assert hist[0]["target_user"] == "Bina Buyer" and hist[0]["admin"] == "Ada Admin"

    # exit ends the token at once; the admin's own session keeps working
    assert client.post(f"{B}/admin/impersonate-end", headers=ih).status_code == 204
    assert client.get(f"{B}/auth/me", headers=ih).status_code == 401
    assert client.get(f"{B}/auth/me", headers=ah).json()["id"] == admin_id
    assert db.scalar(select(AuditLog).where(AuditLog.action == "admin.impersonate.end")).user_id == admin_id


def test_support_session_expires_and_dies_with_admin(client, api, db):
    ah, admin_id = _admin(api, db)
    _, buyer = api.register(roles=["buyer"])
    body = client.post(f"{B}/admin/impersonate/{buyer['user']['id']}", headers=ah, json={}).json()
    ih = {"Authorization": f"Bearer {body['access_token']}"}
    assert client.get(f"{B}/auth/me", headers=ih).status_code == 200
    # the session row expires after the short window
    s = db.scalar(select(UserSession).where(UserSession.user_id == buyer["user"]["id"],
                                            UserSession.device_name.like("Ovelo support%")))
    s.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert client.get(f"{B}/auth/me", headers=ih).status_code == 401

    # a token whose admin signed out stops working too
    body = client.post(f"{B}/admin/impersonate/{buyer['user']['id']}", headers=ah, json={}).json()
    ih = {"Authorization": f"Bearer {body['access_token']}"}
    assert client.post(f"{B}/auth/logout", headers=ah).status_code == 204
    assert client.get(f"{B}/auth/me", headers=ih).status_code == 401


def test_feature_flag_turns_everything_off(client, api, db, monkeypatch):
    ah, _ = _admin(api, db)
    _, buyer = api.register(roles=["buyer"])
    monkeypatch.setattr(settings, "ADMIN_IMPERSONATION_ENABLED", False)
    me = client.get(f"{B}/auth/me", headers=_view(ah, "buyer")).json()
    assert me["switch"] is None and "admin" in me["roles"] and me["can_switch"] is False
    assert client.post(f"{B}/admin/impersonate/{buyer['user']['id']}", headers=ah, json={}).status_code == 403
    assert client.post(f"{B}/admin/view-as", headers=ah, json={"role": "buyer"}).status_code == 403
