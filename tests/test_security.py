import hashlib
import hmac
import json
from urllib.parse import urlencode

import pytest

from security import LoginLimiter, verify_init_data

TOKEN = "123456:TEST-token"


def signed(fields: dict, token: str = TOKEN) -> str:
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    h = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": h})


USER = {"id": 777, "first_name": "Cap", "username": "cap"}


def test_valid_init_data_returns_user():
    data = signed({"auth_date": "1000", "user": json.dumps(USER)})
    assert verify_init_data(data, TOKEN, now=1500)["id"] == 777


def test_tampered_init_data_rejected():
    data = signed({"auth_date": "1000", "user": json.dumps(USER)})
    data = data.replace("777", "778")
    with pytest.raises(ValueError, match="подпись"):
        verify_init_data(data, TOKEN, now=1500)


def test_wrong_bot_token_rejected():
    data = signed({"auth_date": "1000", "user": json.dumps(USER)}, token="other:token")
    with pytest.raises(ValueError):
        verify_init_data(data, TOKEN, now=1500)


def test_expired_init_data_rejected():
    data = signed({"auth_date": "1000", "user": json.dumps(USER)})
    with pytest.raises(ValueError, match="устарела"):
        verify_init_data(data, TOKEN, now=1000 + 86401)


def test_empty_init_data_rejected():
    with pytest.raises(ValueError):
        verify_init_data("", TOKEN, now=1500)


def test_limiter_blocks_after_five_fails_for_window():
    lim = LoginLimiter(max_fails=5, window=900)
    for _ in range(4):
        lim.fail("1.2.3.4", now=0)
    assert not lim.blocked("1.2.3.4", now=0)
    lim.fail("1.2.3.4", now=0)
    assert lim.blocked("1.2.3.4", now=10)
    assert not lim.blocked("5.6.7.8", now=10)
    assert not lim.blocked("1.2.3.4", now=901)


def test_limiter_reset_clears():
    lim = LoginLimiter(max_fails=1, window=900)
    lim.fail("ip", now=0)
    lim.reset("ip")
    assert not lim.blocked("ip", now=1)


from security import client_ip


def test_client_ip_prefers_cloudflare_header():
    assert client_ip({"cf-connecting-ip": "8.8.8.8"}, "10.0.0.1") == "8.8.8.8"


def test_client_ip_uses_rightmost_forwarded_for_not_spoofable_left():
    assert client_ip({"x-forwarded-for": "6.6.6.6, 3.3.3.3"}, "10.0.0.1") == "3.3.3.3"
    assert client_ip({}, "10.0.0.1") == "10.0.0.1"


def test_non_ascii_tokens_do_not_crash():
    with pytest.raises(ValueError):
        verify_init_data("auth_date=1&user=%7B%7D&hash=ж", TOKEN, now=1)




def test_true_client_ip_is_not_trusted():
    assert client_ip({"true-client-ip": "9.9.9.9", "x-forwarded-for": "1.1.1.1, 2.2.2.2"}, "10.0.0.1") == "2.2.2.2"


import asyncio

from security import BodyLimit, TTLCache


def _run_app(limit, chunks, headers=(), path="/", big=None):
    seen = {}

    async def inner(scope, receive, send):
        body = b""
        while True:
            m = await receive()
            body += m.get("body", b"")
            if not m.get("more_body"):
                break
        seen["body"] = body
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    msgs = [{"type": "http.request", "body": c, "more_body": i < len(chunks) - 1} for i, c in enumerate(chunks)]
    sent = []

    async def receive():
        return msgs.pop(0)

    async def send(m):
        sent.append(m)

    scope = {"type": "http", "path": path, "headers": [(k.encode(), v.encode()) for k, v in headers]}
    app = BodyLimit(inner, limit, big=big) if big else BodyLimit(inner, limit)
    asyncio.run(app(scope, receive, send))
    return sent[0]["status"], seen.get("body")


def test_body_limit_passes_small_and_blocks_big():
    assert _run_app(10, [b"12345"]) == (200, b"12345")
    assert _run_app(10, [b"x"], headers=[("content-length", "999")])[0] == 413
    assert _run_app(10, [b"123456", b"789012"])[0] == 413


def test_ttl_cache():
    now = [0.0]
    calls = []
    c = TTLCache(10, clock=lambda: now[0])
    f = lambda: calls.append(1) or len(calls)  # noqa: E731
    assert c.get(f) == 1 and c.get(f) == 1
    now[0] = 11
    assert c.get(f) == 2
    c.clear()
    assert c.get(f) == 3


def test_ttl_cache_ignores_value_computed_before_clear():
    c = TTLCache(100, clock=lambda: 0.0)
    def stale():
        c.clear()  # админ поменял данные, пока считалось старое значение
        return "old"
    assert c.get(stale) == "old"
    assert c.get(lambda: "new") == "new"


def test_body_limit_allows_bigger_body_only_for_listed_path_endings():
    big = {"/api/bracket/image": 100}
    assert _run_app(10, [b"x" * 50], path="/secret/api/bracket/image", big=big)[0] == 200
    assert _run_app(10, [b"x" * 150], path="/secret/api/bracket/image", big=big)[0] == 413
    assert _run_app(10, [b"x" * 50], path="/secret/api/other", big=big)[0] == 413
    assert _run_app(10, [b"x" * 50], path="/api/bracket/image/x", big=big)[0] == 413
