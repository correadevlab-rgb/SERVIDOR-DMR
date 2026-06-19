import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from .paths import SESSION_KEY_FILE, USERS_FILE


HASH_ITERATIONS = 260_000


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, HASH_ITERATIONS)
    return f"pbkdf2_sha256${HASH_ITERATIONS}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt, digest = stored.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        computed = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            _unb64(salt),
            int(iterations),
        )
        return hmac.compare_digest(_b64(computed), digest)
    except Exception:
        return False


def load_users() -> dict:
    ensure_admin_user()
    with USERS_FILE.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def save_users(data: dict) -> None:
    USERS_FILE.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    USERS_FILE.chmod(0o600)


def ensure_admin_user() -> None:
    if USERS_FILE.exists():
        return
    password = os.environ.get("DMR_ADMIN_PASSWORD", "admin123")
    data = {
        "users": [
            {
                "username": "admin",
                "password_hash": password_hash(password),
                "role": "admin",
                "created_at": int(time.time()),
                "must_change_password": password == "admin123",
            }
        ]
    }
    USERS_FILE.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    USERS_FILE.chmod(0o600)


def authenticate(username: str, password: str) -> dict | None:
    users = load_users()
    for user in users.get("users", []):
        if user.get("username") == username and verify_password(password, user.get("password_hash", "")):
            return user
    return None


def update_admin_password(password: str) -> None:
    if len(password) < 8:
        raise ValueError("A senha precisa ter pelo menos 8 caracteres.")
    users = load_users()
    for user in users.get("users", []):
        if user.get("username") == "admin":
            user["password_hash"] = password_hash(password)
            user["must_change_password"] = False
            save_users(users)
            return
    raise ValueError("Usuario admin nao encontrado.")


def _session_key() -> bytes:
    if not SESSION_KEY_FILE.exists():
        SESSION_KEY_FILE.write_text(secrets.token_urlsafe(48), encoding="ascii")
        SESSION_KEY_FILE.chmod(0o600)
    return SESSION_KEY_FILE.read_text(encoding="ascii").strip().encode("ascii")


def create_session(username: str, ttl_seconds: int = 12 * 60 * 60) -> str:
    payload = {
        "sub": username,
        "exp": int(time.time()) + ttl_seconds,
        "nonce": secrets.token_hex(8),
    }
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(_session_key(), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64(sig)}"


def verify_session(token: str | None) -> str | None:
    if not token or "." not in token:
        return None
    body, sig = token.split(".", 1)
    expected = _b64(hmac.new(_session_key(), body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(_unb64(body))
    except Exception:
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    return payload.get("sub")


def safe_backup_name(name: str) -> str:
    return Path(name).name.replace("/", "_").replace("\\", "_")

