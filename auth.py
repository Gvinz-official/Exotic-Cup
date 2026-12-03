"""Пароли админов, коды подтверждения из Telegram и подписанные токены. Только stdlib."""
import base64
import hashlib
import hmac
import re
import secrets
import threading
import time

_N, _R, _P = 2 ** 14, 8, 1
_MAXMEM = 64 * 1024 * 1024
# Один хэш scrypt занимает ~16 МБ. Не больше двух одновременно, иначе поток запросов на вход
# съест всю память бесплатного Render (512 МБ).
SCRYPT_PARALLEL = 2
_SCRYPT_SLOTS = threading.BoundedSemaphore(SCRYPT_PARALLEL)


def _scrypt(password: bytes, salt: bytes, n: int, r: int, p: int, dklen: int = 64) -> bytes:
    with _SCRYPT_SLOTS:
        return hashlib.scrypt(password, salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=dklen)

# Без похожих символов (I l 1 O 0 o) и без & < >, которые ломают HTML в сообщении Telegram
CODE_ALPHABET = "".join(ch for ch in (
    "ABCDEFGHJKLMNPQRSTUVWXYZ" "abcdefghijkmnpqrstuvwxyz" "23456789" "!#$%*+-=?@"
))
CODE_LENGTH = 18

_LOGIN = re.compile(r"^[a-z0-9_.-]{3,32}$")
_ADMIN_PATH = re.compile(r"^/[a-z0-9][a-z0-9_-]{2,40}$")
_RESERVED = {"/api", "/static", "/health", "/tg", "/admin", "/docs", "/redoc", "/openapi"}


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = _scrypt(password.encode(), salt, _N, _R, _P)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(dk)}"


def verify_password(password: str, stored: str | None) -> bool:
    try:
        algo, n, r, p, salt, dk = (stored or "").split("$")
        if algo != "scrypt":
            return False
        expected = _unb64(dk)
        if (int(n), int(r), int(p)) != (_N, _R, _P) or not 16 <= len(expected) <= 64:
            return False
        got = _scrypt((password or "").encode(), _unb64(salt), _N, _R, _P, len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, expected)


# Проверяется, когда логина нет: ответ занимает столько же времени, сколько с настоящим логином
DUMMY_HASH = hash_password(secrets.token_urlsafe(24))


def validate_login(login: str) -> str:
    value = (login or "").strip().lower()
    if not _LOGIN.match(value):
        raise ValueError("Логин: 3–32 символа, латинские буквы, цифры, точка, дефис, подчёркивание")
    return value


def validate_password(password: str) -> str:
    if not 12 <= len(password or "") <= 128:
        raise ValueError("Пароль: от 12 до 128 символов")
    return password


def gen_code(length: int = CODE_LENGTH) -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


def code_digest(secret: str, code: str) -> str:
    return hmac.new(secret.encode(), (code or "").strip().encode(), hashlib.sha256).hexdigest()


def _sig(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def make_token(secret: str, kind: str, admin_id: int, version: int, ttl: int,
               now: float | None = None) -> str:
    exp = int((time.time() if now is None else now) + ttl)
    payload = f"{kind}.{admin_id}.{version}.{exp}"
    return f"{payload}.{_sig(secret, payload)}"


def read_token(secret: str, kind: str, token: str | None,
               now: float | None = None) -> tuple[int, int] | None:
    try:
        t_kind, admin_id, version, exp, sig = (token or "").split(".")
        payload = f"{t_kind}.{admin_id}.{version}.{exp}"
        if not hmac.compare_digest(sig.encode(), _sig(secret, payload).encode()):
            return None
        if t_kind != kind or (time.time() if now is None else now) > int(exp):
            return None
        return int(admin_id), int(version)
    except (ValueError, UnicodeEncodeError):
        return None


def valid_admin_path(path: str | None) -> bool:
    return bool(path) and bool(_ADMIN_PATH.match(path)) and path not in _RESERVED
