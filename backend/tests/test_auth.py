def test_register_login_me(client, api):
    h, data = api.register(roles=["farm_owner", "buyer"], email="owner@example.com")
    assert set(data["user"]["roles"]) == {"farm_owner", "buyer"}
    assert "farm.create" in data["user"]["permissions"]
    r = client.get("/api/v1/auth/me", headers=h)
    assert r.status_code == 200 and r.json()["email"] == "owner@example.com"
    r = client.post("/api/v1/auth/login", json={"identifier": "OWNER@example.com", "password": "secret123"})
    assert r.status_code == 200


def test_password_never_stored_plain(api, db):
    from sqlalchemy import select
    from app.models import User
    api.register(email="p@example.com", password="mypassword1")
    u = db.scalar(select(User).where(User.email == "p@example.com"))
    assert "mypassword1" not in u.password_hash and u.password_hash.startswith("$2")


def test_register_validation_and_duplicates(client, api):
    api.register(email="dup@example.com")
    r = client.post("/api/v1/auth/register", json={"full_name": "X Y", "email": "dup@example.com",
                                                   "password": "secret123", "roles": ["buyer"]})
    assert r.status_code == 409
    r = client.post("/api/v1/auth/register", json={"full_name": "X Y", "email": "a@b.com", "password": "short",
                                                   "roles": ["buyer"]})
    assert r.status_code == 422
    # admin cannot be self-assigned
    r = client.post("/api/v1/auth/register", json={"full_name": "X Y", "email": "c@b.com", "password": "secret123",
                                                   "roles": ["admin"]})
    assert r.status_code == 422


def test_wrong_password_and_no_token(client, api):
    api.register(email="w@example.com")
    assert client.post("/api/v1/auth/login", json={"identifier": "w@example.com", "password": "nope1234"}
                       ).status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_refresh_rotates_and_logout_revokes(client, api):
    h, data = api.register()
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": data["refresh_token"]})
    assert r.status_code == 200
    new = r.json()
    # old refresh token no longer valid (rotation)
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": data["refresh_token"]}).status_code == 401
    h2 = {"Authorization": f"Bearer {new['access_token']}"}
    assert client.post("/api/v1/auth/logout", headers=h2).status_code == 204
    assert client.get("/api/v1/auth/me", headers=h2).status_code == 401


def test_password_reset_flow(client, api):
    api.register(email="reset@example.com")
    r = client.post("/api/v1/auth/password-reset/request", json={"identifier": "reset@example.com"})
    code = r.json()["dev_code"]
    assert client.post("/api/v1/auth/password-reset/confirm", json={
        "identifier": "reset@example.com", "code": "000000" if code != "000000" else "111111",
        "new_password": "newpass123"}).status_code == 400
    assert client.post("/api/v1/auth/password-reset/confirm", json={
        "identifier": "reset@example.com", "code": code, "new_password": "newpass123"}).status_code == 204
    assert client.post("/api/v1/auth/login", json={"identifier": "reset@example.com", "password": "newpass123"}
                       ).status_code == 200
    # unknown identifier does not leak existence
    r = client.post("/api/v1/auth/password-reset/request", json={"identifier": "nobody@example.com"})
    assert r.status_code == 200 and r.json()["dev_code"] is None


def test_phone_verification(client, api):
    h, _ = api.register(phone="+919876543210")
    code = client.post("/api/v1/auth/verify/phone/request", headers=h).json()["dev_code"]
    r = client.post("/api/v1/auth/verify/phone/confirm", json={"code": code}, headers=h)
    assert r.status_code == 200 and r.json()["phone_verified_at"]


def test_sessions_list_and_change_password(client, api):
    h, _ = api.register(email="s@example.com")
    client.post("/api/v1/auth/login", json={"identifier": "s@example.com", "password": "secret123"})
    assert len(client.get("/api/v1/auth/sessions", headers=h).json()) == 2
    assert client.post("/api/v1/auth/change-password", json={"current_password": "secret123",
                                                             "new_password": "another123"}, headers=h).status_code == 204
    assert len(client.get("/api/v1/auth/sessions", headers=h).json()) == 1
