import pytest

from auth import (CODE_ALPHABET, DUMMY_HASH, code_digest, gen_code, hash_password, make_token,
                  read_token, valid_admin_path, validate_login, validate_password, verify_password)


def test_hash_roundtrip_and_wrong_password():
    h = hash_password("correct horse battery")
    assert h.startswith("scrypt$") and "correct" not in h
    assert verify_password("correct horse battery", h)
    assert not verify_password("correct horse batterY", h)


def test_same_password_gets_different_salt():
    assert hash_password("same-password-123") != hash_password("same-password-123")


def test_garbage_hash_is_false_not_crash():
    for bad in ("", "plain", "scrypt$x$y", "scrypt$16384$8$1$!!$!!", None):
        assert not verify_password("whatever-123", bad)


def test_dummy_hash_is_valid_format_and_never_matches_common():
    assert DUMMY_HASH.startswith("scrypt$")
    assert not verify_password("", DUMMY_HASH)


def test_validate_login():
    assert validate_login("  Helper.One ") == "helper.one"
    for bad in ("ab", "x" * 33, "имя", "a b c", "<script>", ""):
        with pytest.raises(ValueError):
            validate_login(bad)


def test_validate_password_length():
    assert validate_password("x" * 12) == "x" * 12
    with pytest.raises(ValueError):
        validate_password("x" * 11)
    with pytest.raises(ValueError):
        validate_password("x" * 129)


def test_code_is_18_chars_from_safe_alphabet():
    codes = {gen_code() for _ in range(200)}
    assert len(codes) == 200
    for c in codes:
        assert len(c) == 18 and set(c) <= set(CODE_ALPHABET)
    assert not set("Il1O0o&<> ") & set(CODE_ALPHABET)
    assert set("!#$%*+-=?@") <= set(CODE_ALPHABET)
    joined = "".join(codes)
    assert any(ch.isdigit() for ch in joined) and any(ch.isupper() for ch in joined)


def test_code_digest_ignores_surrounding_whitespace():
    assert code_digest("k", " AbC#12\n") == code_digest("k", "AbC#12")
    assert code_digest("k", "AbC#12") != code_digest("k", "abc#12")
    assert code_digest("k", "AbC#12") != code_digest("other", "AbC#12")


def test_token_roundtrip_kind_and_expiry():
    t = make_token("s", "session", 7, 3, ttl=100, now=1000)
    assert read_token("s", "session", t, now=1099) == (7, 3)
    assert read_token("s", "session", t, now=1101) is None
    assert read_token("s", "login", t, now=1000) is None
    assert read_token("other", "session", t, now=1000) is None


def test_token_tamper_and_garbage():
    t = make_token("s", "session", 7, 3, ttl=100, now=1000)
    parts = t.split(".")
    parts[1] = "8"
    assert read_token("s", "session", ".".join(parts), now=1000) is None
    for bad in ("", "a.b", "ж.ж.ж.ж.ж", None):
        assert read_token("s", "session", bad, now=1000) is None


def test_valid_admin_path():
    assert valid_admin_path("/panel-test")
    assert valid_admin_path("/hq-3fz8w1")
    for bad in ("", "/", "panel-test", "/a", "/Panel-Test", "/admin/../x", "/api", "/static",
                "/health", "/tg", "/x y", None):
        assert not valid_admin_path(bad), bad


def test_scrypt_concurrency_is_capped(monkeypatch):
    import threading
    import time as _t
    import auth
    state = {"now": 0, "max": 0}
    lock = threading.Lock()
    real = auth.hashlib.scrypt

    def slow(*a, **k):
        with lock:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
        _t.sleep(0.05)
        with lock:
            state["now"] -= 1
        return real(*a, **k)

    monkeypatch.setattr(auth.hashlib, "scrypt", slow)
    threads = [threading.Thread(target=verify_password, args=("pw-123456789", DUMMY_HASH)) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert state["max"] <= auth.SCRYPT_PARALLEL == 2
