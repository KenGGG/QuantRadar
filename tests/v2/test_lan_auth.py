from fastapi.testclient import TestClient
import pytest

from quantradar2.api import create_app
from quantradar2.auth import set_admin_password
from quantradar2.runtime import Runtime

LAN_URL = "http://192.168.8.118:7242"
AUTH = "/api/v2/auth"
STRATEGIES = "/api/v2/strategies"
ADMIN = {"username": "admin", "password": "only-for-temporary-test-runtime"}


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    for variable in ("ADMIN_USER", "ADMIN_PASSWORD", "ALLOW_TAILSCALE"):
        monkeypatch.delenv(f"QUANTRADAR2_{variable}", raising=False)
    return Runtime(tmp_path, tmp_path / "absent.env")


@pytest.fixture
def app(runtime):
    set_admin_password(runtime, ADMIN["password"])
    return create_app(runtime, worker=False)


def test_loopback_and_testclient_keep_api_access(app):
    with TestClient(app) as client:
        assert client.get(STRATEGIES).status_code == 200
        assert client.get(f"{AUTH}/me").json() == {
            "authenticated": False, "username": None, "auth_required": False, "is_lan": False,
        }
    with TestClient(app, base_url="http://127.0.0.1:7242", client=("127.0.0.1", 1234)) as client:
        assert client.get(STRATEGIES).status_code == 200
        assert client.post(f"{AUTH}/logout", headers={"Origin": "http://localhost:5174"}).status_code == 200


def test_lan_host_login_and_logout_from_loopback(app):
    with TestClient(app, base_url=LAN_URL, client=("127.0.0.1", 1234)) as client:
        protected = client.get(STRATEGIES)
        assert protected.status_code == 401
        assert protected.json() == {"detail": "请先使用管理员账号登录"}
        assert client.get(f"{AUTH}/me").json() == {
            "authenticated": False, "username": None, "auth_required": True, "is_lan": True,
        }
        wrong = client.post(f"{AUTH}/login", json={**ADMIN, "password": "wrong"})
        assert wrong.status_code == 401
        assert wrong.json() == {"detail": "管理员账号或密码错误"}
        login = client.post(f"{AUTH}/login", json=ADMIN, headers={"Origin": LAN_URL})
        assert login.status_code == 200
        assert login.json() == {"authenticated": True, "username": "admin"}
        cookie = login.headers["set-cookie"].lower()
        assert cookie.startswith("qr2_session=")
        assert {"httponly", "samesite=lax", "path=/", "max-age=2592000"} <= set(cookie.split("; "))
        assert client.get(STRATEGIES).status_code == 200
        assert client.get(f"{AUTH}/me").json()["username"] == "admin"
        logout = client.post(f"{AUTH}/logout")
        assert logout.json() == {"authenticated": False}
        assert "max-age=0" in logout.headers["set-cookie"].lower()
        assert client.get(STRATEGIES).status_code == 401


def test_session_survives_restart_and_rejects_invalid_tokens(runtime, monkeypatch):
    monkeypatch.setenv("QUANTRADAR2_ADMIN_USER", "operator")
    monkeypatch.setenv("QUANTRADAR2_ADMIN_PASSWORD", "custom")
    monkeypatch.setattr("quantradar2.auth.time.time", lambda: 1_800_000_000)
    with TestClient(create_app(runtime, worker=False), base_url=LAN_URL) as client:
        assert client.post(f"{AUTH}/login", json=ADMIN).status_code == 401
        assert client.post(f"{AUTH}/login", json={
            "username": "operator", "password": "custom",
        }).json() == {"authenticated": True, "username": "operator"}
        cookie = client.cookies["qr2_session"]
    assert len((runtime.root / "auth-secret.key").read_bytes()) == 32
    with TestClient(create_app(runtime, worker=False), base_url=LAN_URL) as client:
        headers = {"Cookie": f"qr2_session={cookie}"}
        assert client.get(STRATEGIES, headers=headers).status_code == 200
        assert client.get(STRATEGIES, headers={"Cookie": f"qr2_session=0{cookie}"}).status_code == 401
        monkeypatch.setattr("quantradar2.auth.time.time", lambda: 1_802_592_000)
        assert client.get(STRATEGIES, headers=headers).status_code == 401


@pytest.mark.parametrize("origin", ["http://example.com", "http://localhost:5174", "http://[bad"])
def test_lan_cross_origin_post_is_rejected(app, origin):
    with TestClient(app, base_url=LAN_URL, client=("192.168.8.20", 1234)) as client:
        response = client.post(f"{AUTH}/login", json=ADMIN, headers={"Origin": origin})
        assert response.status_code == 403


def test_public_client_is_rejected(app):
    with TestClient(app, base_url=LAN_URL, client=("8.8.8.8", 1234)) as client:
        response = client.get(f"{AUTH}/me", headers={"X-Forwarded-For": "127.0.0.1"})
        assert response.status_code == 403
        assert response.json() == {"detail": "仅允许本机或家庭局域网访问"}


@pytest.mark.parametrize("host", ["8.8.8.8:7242", "outside.example:7242", "radar.local\n", "radar.local:70000"])
def test_invalid_lan_host_is_rejected(app, host):
    with TestClient(app, client=("192.168.8.20", 1234)) as client:
        assert client.get(f"{AUTH}/me", headers={"Host": host}).status_code == 403


def test_lan_hostname_and_tailscale_opt_in(app, monkeypatch):
    with TestClient(app, base_url="http://radar.local:7242", client=("192.168.8.20", 1234)) as client:
        assert client.get(STRATEGIES).status_code == 401
    with TestClient(app, base_url="http://100.64.0.1:7242", client=("100.64.0.2", 1234)) as client:
        assert client.get(STRATEGIES).status_code == 403
        monkeypatch.setenv("QUANTRADAR2_ALLOW_TAILSCALE", "1")
        assert client.get(STRATEGIES).status_code == 401


def test_spa_and_after_close_redirect_are_public_on_lan(runtime, tmp_path):
    build = tmp_path / "ui"
    assets = build / "assets"
    assets.mkdir(parents=True)
    (build / "v2.html").write_text("<html>QuantRadar2</html>", encoding="utf-8")
    (build / "favicon.ico").write_bytes(b"icon")
    (assets / "app.js").write_text("console.log('loaded')", encoding="utf-8")
    app = create_app(runtime, worker=False, ui_build=build)
    with TestClient(app, base_url=LAN_URL) as client:
        for path in ("/", "/?section=advisory"):
            response = client.get(path)
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-cache"
        for path in ("/favicon.ico", "/assets/app.js"):
            assert client.get(path).status_code == 200
        response = client.get("/after-close", follow_redirects=False)
        assert response.status_code == 302
        assert response.headers["location"] == "/?section=advisory"


def test_unconfigured_lan_fails_closed_and_password_rotation_revokes_session(runtime):
    with TestClient(create_app(runtime, worker=False), base_url=LAN_URL) as client:
        assert client.post(f"{AUTH}/login", json=ADMIN).status_code == 401
    with pytest.raises(ValueError):
        set_admin_password(runtime, " ")
    set_admin_password(runtime, ADMIN["password"])
    assert ADMIN["password"].encode() not in (runtime.root / "admin-password.pbkdf2").read_bytes()
    with TestClient(create_app(runtime, worker=False), base_url=LAN_URL) as client:
        assert client.post(f"{AUTH}/login", json=ADMIN).status_code == 200
        cookies = {"Cookie": f"qr2_session={client.cookies['qr2_session']}"}
    with TestClient(create_app(runtime, worker=False), base_url=LAN_URL) as client:
        assert client.get(STRATEGIES, headers=cookies).status_code == 200
    set_admin_password(runtime, "another-test-password")
    with TestClient(create_app(runtime, worker=False), base_url=LAN_URL) as client:
        assert client.get(STRATEGIES, headers=cookies).status_code == 401
        assert client.post(f"{AUTH}/login", json=ADMIN).status_code == 401


@pytest.mark.parametrize("path", ["projects", "data/reliability", "advisory/overview"])
def test_merged_routes_require_login(app, path):
    with TestClient(app, base_url=LAN_URL) as client:
        assert client.get(f"/api/v2/{path}").status_code == 401


def test_lan_origin_is_checked_for_reads_as_well_as_writes(app):
    with TestClient(app, base_url=LAN_URL) as client:
        assert client.post(f"{AUTH}/login", json=ADMIN).status_code == 200
        assert client.get(STRATEGIES, headers={"Origin": LAN_URL}).status_code == 200
        for other in ("https://unrelated.example", LAN_URL.replace("http:", "https:"), "null"):
            assert client.get(STRATEGIES, headers={"Origin": other}).status_code == 403


def test_workpaper_and_downloads_require_lan_session(app):
    path = "/api/v2/advisory/signals/not-a-signal/workpaper"
    trends = "/api/v2/advisory/signals/not-a-signal/trends"
    with TestClient(app, base_url=LAN_URL) as client:
        assert client.get(trends).status_code == 401
        for suffix in ("", "?download=xlsx", "?download=csv", "?download=json"):
            assert client.get(path + suffix).status_code == 401
        assert client.post(f"{AUTH}/login", json=ADMIN, headers={"Origin": LAN_URL}).status_code == 200
        assert client.get(path).status_code == 404
        assert client.get(trends).status_code == 404
