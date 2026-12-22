"""Логика входа и управления админами на поддельном хранилище (семантика как у schema.sql)."""
import pytest

from admin_service import AdminService, AuthError
from auth import read_token


class FakeStore:
    def __init__(self):
        self.admins, self.codes, self.audit, self.next_id = {}, {}, [], 1

    def _row(self, a, with_hash=False):
        keys = ["id", "login", "is_owner", "active", "tg_chat_id", "twofa", "session_version"]
        return {k: a[k] for k in keys + (["pw_hash"] if with_hash else [])}

    def admin_bootstrap(self, login, h, reset_2fa, reset_pw):
        owner = next((a for a in self.admins.values() if a["is_owner"]), None)
        if not owner:
            self._insert(login, h, True)
            return
        if reset_2fa:
            owner.update(twofa=False, tg_chat_id=None, session_version=owner["session_version"] + 1)
        if reset_pw:
            owner.update(pw_hash=h, active=True, session_version=owner["session_version"] + 1)

    def _insert(self, login, h, owner=False):
        i = self.next_id
        self.next_id += 1
        self.admins[i] = dict(id=i, login=login.lower(), pw_hash=h, is_owner=owner, active=True,
                              tg_chat_id=None, twofa=False, session_version=1)
        return i

    def admin_by_login(self, login):
        a = next((a for a in self.admins.values() if a["login"] == login.lower()), None)
        return self._row(a, True) if a else None

    def admin_by_id(self, i):
        return self._row(self.admins[i]) if i in self.admins else None

    def admin_list(self):
        return [self._row(a) for a in self.admins.values()]

    def audit_list(self, limit):
        return []

    def _owner(self, actor):
        a = self.admins.get(actor)
        if not (a and a["is_owner"] and a["active"]):
            raise PermissionError("EC020")

    def admin_create(self, actor, login, h):
        self._owner(actor)
        return self._insert(login, h)

    def admin_update(self, actor, i, login, h, active, reset):
        self._owner(actor)
        a = self.admins[i]
        if login:
            a["login"] = login
        if h:
            a["pw_hash"] = h
        if active is not None:
            a["active"] = active
        if reset:
            a.update(twofa=False, tg_chat_id=None)
        if h or active is False or reset:
            a["session_version"] += 1

    def admin_delete(self, actor, i):
        self._owner(actor)
        del self.admins[i]

    def admin_set_password(self, i, h):
        self.admins[i].update(pw_hash=h)
        self.admins[i]["session_version"] += 1

    def admin_set_2fa(self, i, on, chat):
        self.admins[i].update(twofa=on, tg_chat_id=chat if on else None)
        self.admins[i]["session_version"] += 1

    def admin_logout(self, i):
        self.admins[i]["session_version"] += 1

    def code_issue(self, i, purpose, h, chat, ttl):
        self.codes[i] = dict(purpose=purpose, h=h, chat=chat, attempts=0)

    def code_check(self, i, purpose, h):
        c = self.codes.get(i)
        if not c or c["purpose"] != purpose:
            return {"status": "missing", "chat_id": None}
        if c["h"] == h:
            del self.codes[i]
            return {"status": "ok", "chat_id": c["chat"]}
        if c["attempts"] + 1 >= 5:
            del self.codes[i]
            return {"status": "exhausted", "chat_id": None}
        c["attempts"] += 1
        return {"status": "wrong", "chat_id": None}

    def audit_add(self, actor, action, details=""):
        self.audit.append((actor, action, details))


OWNER_PW = "owner-password-123"


@pytest.fixture
def env():
    store, sent = FakeStore(), []
    svc = AdminService(store, secret="s3cret", send_code=lambda chat, code, purpose:
                       sent.append((chat, code, purpose)) or True)
    svc.ensure_owner("Boss", OWNER_PW, False, False)
    return svc, store, sent


def owner_session(svc):
    kind, token = svc.login("boss", OWNER_PW, ip="1.1.1.1")
    assert kind == "session"
    return token


def test_owner_logs_in_without_2fa(env):
    svc, store, _ = env
    me = svc.current(owner_session(svc))
    assert me["login"] == "boss" and me["is_owner"]
    assert store.audit[-1][:2] == ("boss", "вход")


def test_wrong_password_and_unknown_login_give_same_error(env):
    svc, _, _ = env
    with pytest.raises(AuthError) as a:
        svc.login("boss", "wrong-password-1", ip="1.1.1.1")
    with pytest.raises(AuthError) as b:
        svc.login("nobody", "wrong-password-1", ip="1.1.1.1")
    with pytest.raises(AuthError) as c:
        svc.login("<script>", "wrong-password-1", ip="1.1.1.1")
    assert a.value.status == b.value.status == c.value.status == 401
    assert a.value.message == b.value.message == c.value.message == "Неверный логин или пароль"


def test_login_blocked_after_many_failures_per_login_even_from_new_ips(env):
    svc, _, _ = env
    for i in range(30):
        with pytest.raises(AuthError):
            svc.login("boss", "bad-password-xx", ip=f"10.0.{i}.1")
    with pytest.raises(AuthError) as e:
        svc.login("boss", OWNER_PW, ip="10.0.0.99")
    assert e.value.status == 429


def test_disabled_admin_cannot_log_in(env):
    svc, store, _ = env
    token = owner_session(svc)
    owner = svc.current(token)
    hid = svc.create_admin(owner, "helper", "helper-password-1")
    svc.update_admin(owner, hid, active=False)
    with pytest.raises(AuthError) as e:
        svc.login("helper", "helper-password-1", ip="2.2.2.2")
    assert e.value.status == 401


def test_two_factor_flow_and_one_time_code(env):
    svc, store, sent = env
    owner = svc.current(owner_session(svc))
    svc.twofa_start(owner, 555, OWNER_PW)
    chat, code, purpose = sent[-1]
    assert chat == 555 and purpose == "enable" and len(code) == 18
    svc.twofa_confirm(owner, code)
    assert store.admins[owner["id"]]["twofa"]

    kind, ticket = svc.login("boss", OWNER_PW, ip="1.1.1.1")
    assert kind == "code" and read_token("s3cret", "session", ticket) is None
    chat, code, purpose = sent[-1]
    assert chat == 555 and purpose == "login"
    session = svc.verify(ticket, " " + code + "\n")
    assert svc.current(session)["login"] == "boss"
    with pytest.raises(AuthError):
        svc.verify(ticket, code)


def test_wrong_code_five_times_burns_it(env):
    svc, store, sent = env
    owner = svc.current(owner_session(svc))
    svc.twofa_start(owner, 555, OWNER_PW)
    svc.twofa_confirm(owner, sent[-1][1])
    _, ticket = svc.login("boss", OWNER_PW, ip="1.1.1.1")
    good = sent[-1][1]
    for _ in range(4):
        with pytest.raises(AuthError) as e:
            svc.verify(ticket, "WRONG")
        assert e.value.status == 401
    with pytest.raises(AuthError) as e:
        svc.verify(ticket, "WRONG")
    assert e.value.status == 429
    with pytest.raises(AuthError):
        svc.verify(ticket, good)


def test_enable_2fa_rejects_bad_chat_id_and_failed_send(env):
    svc, store, _ = env
    owner = svc.current(owner_session(svc))
    for bad in (0, -5, 10 ** 16):
        with pytest.raises(AuthError):
            svc.twofa_start(owner, bad, OWNER_PW)
    svc.send_code = lambda *a: False
    with pytest.raises(AuthError) as e:
        svc.twofa_start(owner, 555, OWNER_PW)
    assert e.value.status == 502
    assert not store.admins[owner["id"]]["twofa"]


def test_disable_2fa_needs_password(env):
    svc, store, sent = env
    owner = svc.current(owner_session(svc))
    svc.twofa_start(owner, 555, OWNER_PW)
    svc.twofa_confirm(owner, sent[-1][1])
    with pytest.raises(AuthError):
        svc.twofa_disable(owner, "wrong-password-1")
    svc.twofa_disable(owner, OWNER_PW)
    assert not store.admins[owner["id"]]["twofa"]


def test_password_change_revokes_old_sessions(env):
    svc, _, _ = env
    old = owner_session(svc)
    owner = svc.current(old)
    with pytest.raises(AuthError):
        svc.change_password(owner, "wrong-current-1", "brand-new-password")
    new = svc.change_password(owner, OWNER_PW, "brand-new-password")
    with pytest.raises(AuthError) as e:
        svc.current(old)
    assert e.value.status == 401
    assert svc.current(new)["login"] == "boss"


def test_logout_revokes_session(env):
    svc, _, _ = env
    t = owner_session(svc)
    svc.logout(svc.current(t))
    with pytest.raises(AuthError):
        svc.current(t)


def test_regular_admin_cannot_manage_admins(env):
    svc, _, _ = env
    owner = svc.current(owner_session(svc))
    svc.create_admin(owner, "helper", "helper-password-1")
    _, t = svc.login("helper", "helper-password-1", ip="3.3.3.3")
    helper = svc.current(t)
    for call in (lambda: svc.create_admin(helper, "evil", "evil-password-1"),
                 lambda: svc.update_admin(helper, owner["id"], password="hijack-password"),
                 lambda: svc.delete_admin(helper, owner["id"]),
                 lambda: svc.list_admins(helper),
                 lambda: svc.audit_log(helper)):
        with pytest.raises(AuthError) as e:
            call()
        assert e.value.status == 403


def test_owner_cannot_disable_or_delete_self(env):
    svc, _, _ = env
    owner = svc.current(owner_session(svc))
    with pytest.raises(AuthError) as e:
        svc.update_admin(owner, owner["id"], active=False)
    assert e.value.status == 409
    with pytest.raises(AuthError):
        svc.delete_admin(owner, owner["id"])


def test_create_admin_validates_input(env):
    svc, _, _ = env
    owner = svc.current(owner_session(svc))
    with pytest.raises(AuthError) as e:
        svc.create_admin(owner, "x", "helper-password-1")
    assert e.value.status == 422
    with pytest.raises(AuthError):
        svc.create_admin(owner, "helper", "short")


def test_garbage_session_is_401(env):
    svc, _, _ = env
    for bad in ("", "x", None):
        with pytest.raises(AuthError) as e:
            svc.current(bad)
        assert e.value.status == 401


def test_owner_reset_env_flags(env):
    svc, store, sent = env
    owner = svc.current(owner_session(svc))
    svc.twofa_start(owner, 555, OWNER_PW)
    svc.twofa_confirm(owner, sent[-1][1])
    svc.ensure_owner("boss", "recovered-password-1", True, True)
    kind, _ = svc.login("boss", "recovered-password-1", ip="1.1.1.1")
    assert kind == "session"


def test_2fa_start_requires_password_and_changes_revoke_sessions(env):
    svc, store, sent = env
    t = owner_session(svc)
    owner = svc.current(t)
    with pytest.raises(AuthError) as e:
        svc.twofa_start(owner, 555, "wrong-password-1")
    assert e.value.status == 403
    svc.twofa_start(owner, 555, OWNER_PW)
    new = svc.twofa_confirm(owner, sent[-1][1])
    with pytest.raises(AuthError):
        svc.current(t)
    assert svc.current(new)["twofa"]


def test_login_code_sends_are_limited(env):
    svc, store, sent = env
    owner = svc.current(owner_session(svc))
    svc.twofa_start(owner, 555, OWNER_PW)
    svc.twofa_confirm(owner, sent[-1][1])
    for _ in range(4):  # 5 кодов за 15 минут всего, один ушёл на включение
        assert svc.login("boss", OWNER_PW, ip="1.1.1.1")[0] == "code"
    with pytest.raises(AuthError) as e:
        svc.login("boss", OWNER_PW, ip="1.1.1.1")
    assert e.value.status == 429


def test_2fa_without_chat_fails_closed(env):
    svc, store, _ = env
    store.admins[1].update(twofa=True, tg_chat_id=None)
    with pytest.raises(AuthError) as e:
        svc.login("boss", OWNER_PW, ip="1.1.1.1")
    assert e.value.status == 503


def test_lockout_is_per_login_and_ip_first(env):
    svc, _, _ = env
    for _ in range(5):
        with pytest.raises(AuthError):
            svc.login("boss", "bad-password-xx", ip="6.6.6.6")
    with pytest.raises(AuthError) as e:
        svc.login("boss", OWNER_PW, ip="6.6.6.6")
    assert e.value.status == 429
    assert svc.login("boss", OWNER_PW, ip="7.7.7.7")[0] == "session"


def test_ensure_owner_quiet_without_env(env):
    svc, _, _ = env
    assert svc.ensure_owner(None, None, False, False) is False


def test_senior_reads_journal_and_admins_but_cannot_manage(env):
    svc, _, _ = env
    owner = svc.current(owner_session(svc))
    svc.create_admin(owner, "senior", "senior-password-1")
    _, t = svc.login("senior", "senior-password-1", ip="4.4.4.4")
    senior = {**svc.current(t), "is_senior": True}
    assert isinstance(svc.list_admins(senior), list)
    assert isinstance(svc.audit_log(senior), list)
    for call in (lambda: svc.create_admin(senior, "evil", "evil-password-1"),
                 lambda: svc.update_admin(senior, owner["id"], password="hijack-password"),
                 lambda: svc.delete_admin(senior, owner["id"])):
        with pytest.raises(AuthError) as e:
            call()
        assert e.value.status == 403
