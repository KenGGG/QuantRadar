"""LAN access policy and signed administrator sessions."""

import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import tempfile
import time

SESSION_COOKIE = "qr2_session"
SESSION_MAX_AGE = 30 * 24 * 60 * 60
LAN_NETWORKS = tuple(map(ipaddress.ip_network, (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
)))
TAILSCALE_NETWORK = ipaddress.ip_network("100.64.0.0/10")
HOST_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
HOST_AUTHORITY = re.compile(
    r"(\[[0-9a-f:.]+\]|[a-z0-9.-]+)(?::([0-9]{1,5}))?", re.ASCII
)


def _ip_address(value):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def is_loopback_ip(ip_str: str) -> bool:
    address = _ip_address(ip_str)
    return address is not None and address.is_loopback


def is_allowed_lan_ip(ip_str: str) -> bool:
    address = _ip_address(ip_str)
    if address is None:
        return False
    return (
        address.is_loopback
        or any(address in network for network in LAN_NETWORKS)
        or (os.environ.get("QUANTRADAR2_ALLOW_TAILSCALE") == "1"
            and address in TAILSCALE_NETWORK)
    )


def _host_authority(value):
    match = HOST_AUTHORITY.fullmatch(value.lower())
    if not match:
        return None
    hostname, port = match.groups()
    if port is not None and not 1 <= int(port) <= 65535:
        return None
    if hostname.startswith("["):
        hostname = hostname[1:-1]
        if ":" not in hostname or _ip_address(hostname) is None:
            return None
    return hostname, int(port) if port else None


def _is_loopback_client(request) -> bool:
    return request.client is not None and (
        is_loopback_ip(request.client.host) or request.client.host == "testclient"
    )


def is_allowed_source(request) -> bool:
    return request.client is not None and (
        is_allowed_lan_ip(request.client.host) or request.client.host == "testclient"
    )


def is_allowed_host(request) -> bool:
    hosts = request.headers.getlist("host")
    parsed = _host_authority(hosts[0]) if len(hosts) == 1 else None
    if parsed is None:
        return False
    hostname, _ = parsed
    if _ip_address(hostname) is not None:
        return is_allowed_lan_ip(hostname)
    if hostname == "testserver":
        return request.client is not None and request.client.host == "testclient"
    if _is_loopback_client(request):
        machine = socket.gethostname().lower().split(".")[0]
        return hostname in {"localhost", machine, f"{machine}.local"}
    return (
        re.fullmatch(rf"{HOST_LABEL}(?:\.local)?", hostname) is not None
        and not hostname.isdecimal()
    )


def is_lan_request(request) -> bool:
    host = _host_authority(request.headers.get("host", ""))
    host_ip = _ip_address(host[0]) if host else None
    return (
        not _is_loopback_client(request)
        or (host_ip is not None and not host_ip.is_loopback)
    )


def verify_origin(request) -> bool:
    origins = request.headers.getlist("origin")
    if not origins:
        return True
    origin = re.fullmatch(r"https?://([^/?#\s]+)", origins[0]) if len(origins) == 1 else None
    if origin is None or not origins[0].startswith(request.url.scheme + "://"):
        return False
    origin_host = _host_authority(origin[1])
    if origin_host is None:
        return False
    return origin_host == _host_authority(request.headers.get("host", "")) or (
        not is_lan_request(request)
        and origin_host in {("127.0.0.1", 5174), ("localhost", 5174)}
    )


def password_digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)


def set_admin_password(runtime, password):
    """Publish a salted verifier, never the password, in this installation only."""
    if not password or not password.strip():
        raise ValueError("管理员密码不能为空")
    runtime.root.mkdir(parents=True, exist_ok=True)
    salt = secrets.token_bytes(32)
    content = salt + password_digest(password, salt)
    with tempfile.NamedTemporaryFile(dir=runtime.root, delete=False) as tmp:
        tmp.write(content)
    try:
        os.replace(tmp.name, runtime.root / "admin-password.pbkdf2")
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)


class AdminAuth:
    def __init__(self, runtime):
        self.username = os.environ.get("QUANTRADAR2_ADMIN_USER", "admin")
        key = self._load_key(runtime.root / "auth-secret.key")
        password = os.environ.get("QUANTRADAR2_ADMIN_PASSWORD")
        if password is not None:
            self._password_salt = hmac.digest(key, b"password-salt", "sha256")
            self._password_hash = password_digest(password, self._password_salt) if password.strip() else None
        else:
            try:
                data = (runtime.root / "admin-password.pbkdf2").read_bytes()
            except FileNotFoundError:
                data = b""
            self._password_salt = data[:32]
            self._password_hash = data[32:] if len(data) == 64 else None
        # Changing or clearing the password also invalidates existing sessions.
        self._key = hmac.digest(key, b"session:" + (self._password_hash or b""), "sha256")

    @staticmethod
    def _load_key(path):
        try:
            key = path.read_bytes()
        except FileNotFoundError:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Publish the complete key atomically without replacing a concurrent winner.
            temporary = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
            try:
                with temporary:
                    temporary.write(secrets.token_bytes(32))
                try:
                    os.link(temporary.name, path)
                except FileExistsError:
                    pass
            finally:
                os.unlink(temporary.name)
            key = path.read_bytes()
        if len(key) != 32:
            raise ValueError("Invalid auth-secret.key length")
        return key

    def verify_credentials(self, username, password):
        if self._password_hash is None:
            return False
        actual = password_digest(password, self._password_salt)
        return hmac.compare_digest(actual, self._password_hash) and username == self.username

    def _signature(self, payload):
        return hmac.digest(self._key, payload.encode("ascii"), "sha256").hex()

    def issue_session(self):
        issued = int(time.time())
        payload = json.dumps(
            {"username": self.username, "iat": issued, "exp": issued + SESSION_MAX_AGE}
        ).encode("ascii").hex()
        return f"{payload}.{self._signature(payload)}"

    def session_username(self, request):
        if self._password_hash is None:
            return None
        token = request.cookies.get(SESSION_COOKIE, "")
        payload, _, signature = token.partition(".")
        if not payload or not payload.isascii() or not signature.isascii():
            return None
        if not hmac.compare_digest(self._signature(payload), signature):
            return None
        session = json.loads(bytes.fromhex(payload))
        if session["username"] == self.username and session["iat"] <= time.time() < session["exp"]:
            return self.username
        return None
