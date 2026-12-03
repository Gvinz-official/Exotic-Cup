import hashlib
import hmac
import json
from urllib.parse import urlencode

import pytest

from security import LoginLimiter, check_session, make_session, verify_init_data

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


def test_session_valid_until_ttl():
    tok = make_session("s3cret", ttl=100, now=1000)
    assert check_session(tok, "s3cret", now=1099)
    assert not check_session(tok, "s3cret", now=1101)


def test_session_rejects_tampering_and_other_secret():
    tok = make_session("s3cret", ttl=100, now=1000)
    iat, exp, sig = tok.split(".")
    assert not check_session(f"{iat}.{int(exp) + 9999}.{sig}", "s3cret", now=1000)
    assert not check_session(tok, "other", now=1000)
    assert not check_session("garbage", "s3cret", now=1000)
    assert not check_session("", "s3cret", now=1000)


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
    h = {"true-client-ip": "9.9.9.9", "x-forwarded-for": "1.1.1.1, 2.2.2.2"}
    assert client_ip(h, "10.0.0.1") == "9.9.9.9"
    assert client_ip({"cf-connecting-ip": "8.8.8.8"}, "10.0.0.1") == "8.8.8.8"


def test_client_ip_uses_rightmost_forwarded_for_not_spoofable_left():
    assert client_ip({"x-forwarded-for": "6.6.6.6, 3.3.3.3"}, "10.0.0.1") == "3.3.3.3"
    assert client_ip({}, "10.0.0.1") == "10.0.0.1"


def test_non_ascii_tokens_do_not_crash():
    assert not check_session("1.ж", "s3cret", now=0)
    with pytest.raises(ValueError):
        verify_init_data("auth_date=1&user=%7B%7D&hash=ж", TOKEN, now=1)


from security import session_key


def test_session_key_changes_with_password():
    assert session_key("s", "password-one-123") != session_key("s", "password-two-123")
    assert session_key("s", "pw-123456789012") == session_key("s", "pw-123456789012")


def test_logout_revokes_sessions_issued_before():
    tok = make_session("s3cret", ttl=1000, now=100)
    assert check_session(tok, "s3cret", now=200, not_before=0)
    assert not check_session(tok, "s3cret", now=200, not_before=150)
    newer = make_session("s3cret", ttl=1000, now=160)
    assert check_session(newer, "s3cret", now=200, not_before=150)
