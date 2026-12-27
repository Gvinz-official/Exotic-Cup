"""Проверка подписи Telegram, сессии админки и защита входа от перебора. Только stdlib."""
import hashlib
import hmac
import json
import time
from typing import Any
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


def client_ip(headers, fallback: str) -> str:
    """IP посетителя за Cloudflare/Render. Левую часть X-Forwarded-For подделывает клиент,
    True-Client-IP есть только у Cloudflare Enterprise — ему не верим. Берём CF-Connecting-IP,
    без него — правый (добавленный прокси) адрес. Подделка возможна при прямом заходе на origin,
    поэтому жёсткая блокировка привязана к паре логин+IP, а не только к IP."""
    value = (headers.get("cf-connecting-ip") or "").strip()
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


class TTLCache:
    """Одно значение на ttl секунд (например, счётчик мест, чтобы не будить Neon на каждый запрос)."""

    def __init__(self, ttl: float, clock=time.monotonic):
        self.ttl, self.clock = ttl, clock
        self._value, self._until = None, -1.0
        self._generation = 0

    def get(self, compute) -> Any:
        now = self.clock()
        if now < self._until:
            return self._value
        generation = self._generation
        value = compute()
        # если пока считали, данные поменялись (clear) — не кэшируем устаревшее
        if generation == self._generation:
            self._value, self._until = value, now + self.ttl
        return value

    def clear(self) -> None:
        self._generation += 1
        self._until = -1.0


class BodyLimit:
    """ASGI-middleware: тело запроса больше limit байт → 413, не читая его в память целиком."""

    def __init__(self, app, limit: int, big: dict[str, int] | None = None):
        """big: окончание пути → свой лимит (картинка сетки больше обычной формы)."""
        self.app, self.limit, self.big = app, limit, big or {}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        limit = next((n for end, n in self.big.items() if path.endswith(end)), self.limit)
        for key, value in scope.get("headers", []):
            if key == b"content-length":
                try:
                    if int(value) > limit:
                        return await self._reject(send)
                except ValueError:
                    return await self._reject(send)
        seen = 0

        async def limited():
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > limit:
                raise _TooLarge()
            return message

        try:
            await self.app(scope, limited, send)
        except _TooLarge:
            await self._reject(send)

    @staticmethod
    async def _reject(send):
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": b'{"detail":"Request too large"}'})


class _TooLarge(Exception):
    pass
