"""Проверка подписи Telegram, сессии админки и защита входа от перебора. Только stdlib."""
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl


def verify_init_data(init_data: str, bot_token: str, max_age: int = 86400,
                     now: float | None = None) -> dict:
    """Возвращает пользователя Telegram, если initData подписан этим ботом и не устарел."""
    parsed = dict(parse_qsl(init_data or "", keep_blank_values=True))
    received = parsed.pop("hash", None)
    if not received:
        raise ValueError("Откройте форму через кнопку в Telegram-боте")
    check = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc.encode(), received.encode()):
        raise ValueError("Неверная подпись Telegram")
    now = time.time() if now is None else now
    try:
        auth_date = int(parsed.get("auth_date", "0"))
        user = json.loads(parsed["user"])
    except (ValueError, KeyError):
        raise ValueError("Неверная подпись Telegram")
    if now - auth_date > max_age:
        raise ValueError("Сессия устарела, откройте приложение заново")
    return user


def _sign(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def session_key(secret: str, password: str) -> str:
    """Ключ подписи сессий зависит от пароля: смена пароля выкидывает все старые входы."""
    return hmac.new(secret.encode(), f"pw:{password}".encode(), hashlib.sha256).hexdigest()


def make_session(secret: str, ttl: int = 43200, now: float | None = None) -> str:
    iat = int(time.time() if now is None else now)
    exp = iat + ttl
    return f"{iat}.{exp}.{_sign(secret, f'admin:{iat}:{exp}')}"


def check_session(token: str, secret: str, now: float | None = None, not_before: float = 0) -> bool:
    try:
        iat_s, exp_s, sig = (token or "").split(".", 2)
        iat, exp = int(iat_s), int(exp_s)
    except ValueError:
        return False
    if not hmac.compare_digest(sig.encode(), _sign(secret, f"admin:{iat}:{exp}").encode()):
        return False
    now = time.time() if now is None else now
    return iat >= not_before and now <= exp


def client_ip(headers, fallback: str) -> str:
    """IP посетителя за Cloudflare/Render. Левую часть X-Forwarded-For подделывает клиент,
    поэтому берём заголовок Cloudflare, а без него — правый (добавленный прокси) адрес."""
    for name in ("true-client-ip", "cf-connecting-ip"):
        value = (headers.get(name) or "").strip()
        if value:
            return value
    fwd = [p.strip() for p in (headers.get("x-forwarded-for") or "").split(",") if p.strip()]
    return fwd[-1] if fwd else fallback


class LoginLimiter:
    """После max_fails неверных паролей с одного IP вход закрыт на window секунд."""

    def __init__(self, max_fails: int = 5, window: int = 900):
        self.max_fails, self.window = max_fails, window
        self._fails: dict[str, list[float]] = {}

    def _recent(self, ip: str, now: float) -> list[float]:
        fails = [t for t in self._fails.get(ip, []) if now - t < self.window]
        if fails:
            self._fails[ip] = fails
        else:
            self._fails.pop(ip, None)
        return fails

    def blocked(self, ip: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        return len(self._recent(ip, now)) >= self.max_fails

    def fail(self, ip: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self._fails[ip] = self._recent(ip, now) + [now]

    def reset(self, ip: str) -> None:
        self._fails.pop(ip, None)
