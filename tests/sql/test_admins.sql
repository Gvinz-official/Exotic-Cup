-- Тесты админ-аккаунтов, кодов подтверждения и журнала.
\set ON_ERROR_STOP 1

CREATE OR REPLACE FUNCTION pg_temp.expect_err(sql text, code text) RETURNS void AS $$
BEGIN
  EXECUTE sql;
  RAISE EXCEPTION 'expected % but call succeeded: %', code, sql;
EXCEPTION WHEN OTHERS THEN
  IF SQLSTATE <> code THEN
    RAISE EXCEPTION 'expected %, got % (%) for %', code, SQLSTATE, SQLERRM, sql;
  END IF;
END $$ LANGUAGE plpgsql;

-- 1. bootstrap создаёт главного один раз
DO $$
DECLARE r record;
BEGIN
  PERFORM admin_bootstrap('Owner', 'hash1', false, false);
  PERFORM admin_bootstrap('other', 'hash2', false, false);
  ASSERT (SELECT count(*) FROM admins) = 1, 'only one owner';
  SELECT * INTO r FROM admin_by_login('OWNER');
  ASSERT r.login = 'owner' AND r.pw_hash = 'hash1' AND r.is_owner AND r.active, 'owner created, login lowercased';
END $$;

-- 2. аварийный сброс 2FA и пароля главного
DO $$
DECLARE v int; r record;
BEGIN
  PERFORM admin_set_2fa((SELECT id FROM admins WHERE login = 'owner'), true, 555);
  SELECT session_version INTO v FROM admins WHERE login = 'owner';
  PERFORM admin_bootstrap('owner', 'newhash', true, true);
  SELECT * INTO r FROM admin_by_login('owner');
  ASSERT NOT r.twofa AND r.tg_chat_id IS NULL, '2fa reset';
  ASSERT r.pw_hash = 'newhash', 'password reset';
  ASSERT r.session_version > v, 'sessions revoked';
END $$;

-- 3. главный создаёт админа; дубль логина в другом регистре -> EC022
DO $$
DECLARE owner_id bigint := (SELECT id FROM admins WHERE login = 'owner'); new_id bigint;
BEGIN
  new_id := admin_create(owner_id, 'Helper', 'h');
  ASSERT (SELECT login FROM admins WHERE id = new_id) = 'helper', 'created lowercased';
  ASSERT NOT (SELECT is_owner FROM admins WHERE id = new_id), 'not owner';
END $$;
SELECT pg_temp.expect_err($q$SELECT admin_create((SELECT id FROM admins WHERE login='owner'), 'HELPER', 'x')$q$, 'EC022');

-- 4. обычный админ не может управлять админами
SELECT pg_temp.expect_err($q$SELECT admin_create((SELECT id FROM admins WHERE login='helper'), 'evil', 'x')$q$, 'EC020');
SELECT pg_temp.expect_err($q$SELECT admin_update((SELECT id FROM admins WHERE login='helper'), (SELECT id FROM admins WHERE login='owner'), NULL, 'x', NULL, NULL)$q$, 'EC020');
SELECT pg_temp.expect_err($q$SELECT admin_delete((SELECT id FROM admins WHERE login='helper'), (SELECT id FROM admins WHERE login='owner'))$q$, 'EC020');

-- 5. главный не может отключить или удалить себя; несуществующий -> EC023
SELECT pg_temp.expect_err($q$SELECT admin_update((SELECT id FROM admins WHERE login='owner'), (SELECT id FROM admins WHERE login='owner'), NULL, NULL, false, NULL)$q$, 'EC021');
SELECT pg_temp.expect_err($q$SELECT admin_delete((SELECT id FROM admins WHERE login='owner'), (SELECT id FROM admins WHERE login='owner'))$q$, 'EC021');
SELECT pg_temp.expect_err($q$SELECT admin_delete((SELECT id FROM admins WHERE login='owner'), 999999)$q$, 'EC023');

-- 6. отключённый главным админ не может управлять, даже если бы был главным
DO $$
DECLARE o bigint := (SELECT id FROM admins WHERE login = 'owner');
        h bigint := (SELECT id FROM admins WHERE login = 'helper'); v int;
BEGIN
  SELECT session_version INTO v FROM admins WHERE id = h;
  PERFORM admin_update(o, h, 'helper2', 'h2', false, true);
  ASSERT (SELECT login FROM admins WHERE id = h) = 'helper2', 'renamed';
  ASSERT NOT (SELECT active FROM admins WHERE id = h), 'disabled';
  ASSERT (SELECT session_version FROM admins WHERE id = h) > v, 'sessions revoked on disable';
  PERFORM admin_update(o, h, NULL, NULL, true, NULL);
  ASSERT (SELECT active FROM admins WHERE id = h), 're-enabled';
END $$;

-- 7. смена своего пароля и выход увеличивают версию
DO $$
DECLARE h bigint := (SELECT id FROM admins WHERE login = 'helper2'); v int;
BEGIN
  SELECT session_version INTO v FROM admins WHERE id = h;
  PERFORM admin_set_password(h, 'p3');
  PERFORM admin_logout(h);
  ASSERT (SELECT session_version FROM admins WHERE id = h) = v + 2, 'version bumped twice';
  ASSERT (SELECT pw_hash FROM admins WHERE id = h) = 'p3', 'password set';
END $$;

-- 8. коды: 4 неверных -> EC011, 5-й -> EC012, затем даже верный -> EC010
DO $$ BEGIN
  PERFORM code_issue((SELECT id FROM admins WHERE login = 'helper2'), 'login', 'GOOD', NULL, 300);
END $$;
DO $$
DECLARE h bigint := (SELECT id FROM admins WHERE login = 'helper2');
BEGIN
  FOR i IN 1..4 LOOP
    ASSERT (SELECT status FROM code_check(h, 'login', 'bad')) = 'wrong', 'wrong #' || i;
  END LOOP;
  ASSERT (SELECT status FROM code_check(h, 'login', 'bad')) = 'exhausted', '5th exhausts';
  ASSERT (SELECT status FROM code_check(h, 'login', 'GOOD')) = 'missing', 'code burned';
END $$;

-- 9. верный код возвращает chat_id и одноразовый; другая цель не подходит; истёкший -> EC010
DO $$
DECLARE h bigint := (SELECT id FROM admins WHERE login = 'helper2');
BEGIN
  PERFORM code_issue(h, 'enable', 'C1', 777, 300);
  ASSERT (SELECT chat_id FROM code_check(h, 'enable', 'C1')) = 777, 'returns chat id';
  ASSERT (SELECT status FROM code_check(h, 'enable', 'C1')) = 'missing', 'one-time';
  PERFORM code_issue(h, 'login', 'C2', NULL, -1);
  ASSERT (SELECT status FROM code_check(h, 'login', 'C2')) = 'missing', 'expired';
  PERFORM code_issue(h, 'login', 'C3', NULL, 300);
  ASSERT (SELECT status FROM code_check(h, 'enable', 'C3')) = 'missing', 'other purpose';
  ASSERT (SELECT status FROM code_check(h, 'login', 'C3')) = 'ok', 'right purpose';
END $$;

-- 10. журнал и список без хэшей
DO $$
DECLARE r record;
BEGIN
  PERFORM audit_add('owner', 'limit', '32 -> 40');
  SELECT * INTO r FROM audit_list(10) LIMIT 1;
  ASSERT r.actor = 'owner' AND r.action = 'limit', 'audit row';
  ASSERT (SELECT count(*) FROM admin_list()) = 2, 'list';
END $$;

-- 11. удаление главным
DO $$ BEGIN
  PERFORM admin_delete((SELECT id FROM admins WHERE login='owner'), (SELECT id FROM admins WHERE login='helper2'));
  ASSERT (SELECT count(*) FROM admins) = 1, 'deleted';
END $$;

-- 12. роль приложения не читает таблицы админов напрямую, но вызывает функции
SET ROLE exotic_app;
SELECT pg_temp.expect_err($q$SELECT pw_hash FROM admins$q$, '42501');
SELECT pg_temp.expect_err($q$SELECT * FROM admin_codes$q$, '42501');
SELECT pg_temp.expect_err($q$DELETE FROM audit_log$q$, '42501');
DO $$ BEGIN
  ASSERT (SELECT count(*) FROM admin_by_login('owner')) = 1, 'app can call';
END $$;
RESET ROLE;

-- 13. включение/выключение входа с кодом завершает сессии; включить без чата нельзя
DO $$
DECLARE o bigint := (SELECT id FROM admins WHERE login = 'owner'); v int;
BEGIN
  SELECT session_version INTO v FROM admins WHERE id = o;
  PERFORM admin_set_2fa(o, true, 42);
  ASSERT (SELECT session_version FROM admins WHERE id = o) = v + 1, '2fa on bumps version';
  PERFORM admin_set_2fa(o, false, NULL);
  ASSERT (SELECT session_version FROM admins WHERE id = o) = v + 2, '2fa off bumps version';
END $$;
SELECT pg_temp.expect_err($q$SELECT admin_set_2fa((SELECT id FROM admins WHERE login='owner'), true, NULL)$q$, '23514');
