-- Exotic Cup: схема базы для Neon Postgres.
-- Выполните целиком в Neon Console → SQL Editor от владельца базы (neondb_owner).
-- Скрипт можно запускать повторно: он ничего не удаляет.

CREATE TABLE IF NOT EXISTS teams (
    id          bigserial PRIMARY KEY,
    created_at  timestamptz NOT NULL DEFAULT now(),
    team_name   text   NOT NULL CHECK (char_length(team_name) BETWEEN 2 AND 40),
    captain     text   NOT NULL CHECK (char_length(captain) BETWEEN 2 AND 60),
    contact     text   NOT NULL CHECK (char_length(contact) BETWEEN 3 AND 60),
    players     jsonb  NOT NULL,
    tg_id       bigint NOT NULL UNIQUE,
    tg_username text
);
CREATE UNIQUE INDEX IF NOT EXISTS teams_name_uniq ON teams (lower(btrim(team_name)));

CREATE TABLE IF NOT EXISTS settings (
    key   text PRIMARY KEY,
    value text NOT NULL
);
INSERT INTO settings (key, value) VALUES ('max_teams', '32') ON CONFLICT (key) DO NOTHING;
INSERT INTO settings (key, value) VALUES ('registration_open', '1'), ('bracket_state', 'none')
ON CONFLICT (key) DO NOTHING;

-- Сетка на вылет: матч (round, slot) питает (round+1, slot/2), чётный slot → team_a, нечётный → team_b.
CREATE TABLE IF NOT EXISTS matches (
    id      bigserial PRIMARY KEY,
    round   int NOT NULL CHECK (round >= 1),
    slot    int NOT NULL CHECK (slot >= 0),
    team_a  bigint REFERENCES teams(id),
    team_b  bigint REFERENCES teams(id),
    winner  bigint REFERENCES teams(id),
    UNIQUE (round, slot),
    CHECK (winner IS NULL OR winner = team_a OR winner = team_b)
);
-- Расписание матча и статусы доставки уведомлений: NULL — ждёт, ok/fail/skip, для результата ещё undo.
ALTER TABLE matches ADD COLUMN IF NOT EXISTS starts_at     timestamptz;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS lobby_code    text CHECK (char_length(lobby_code) <= 64);
ALTER TABLE matches ADD COLUMN IF NOT EXISTS referee       text CHECK (char_length(referee) <= 60);
ALTER TABLE matches ADD COLUMN IF NOT EXISTS lobby_at      timestamptz;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS technical     boolean NOT NULL DEFAULT false;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS time_sent     text;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS reminder_sent text;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS lobby_sent    text;
-- Матчи, сыгранные до появления уведомлений, не должны получить старые итоги после обновления.
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_name = 'matches' AND column_name = 'result_sent') THEN
        ALTER TABLE matches ADD COLUMN result_sent text;
        UPDATE matches SET result_sent = 'skip' WHERE winner IS NOT NULL;
    END IF;
END $$;
INSERT INTO settings (key, value) VALUES ('tg_channel', ''), ('youtube_url', '') ON CONFLICT (key) DO NOTHING;

-- Регистрация: одна транзакция под блокировкой, поэтому две заявки
-- на последнее место не пройдут обе.
-- Ошибки: EC001 мест нет, EC002 название занято, EC003 этот Telegram уже зарегистрировал команду.
CREATE OR REPLACE FUNCTION register_team(
    p_team text, p_captain text, p_contact text, p_players jsonb,
    p_tg_id bigint, p_tg_username text)
RETURNS TABLE (place int, total int, max_teams int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_max int;
    v_total int;
    v_name text := btrim(p_team);
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    IF COALESCE((SELECT value FROM settings WHERE key = 'registration_open'), '1') <> '1'
       OR COALESCE((SELECT value FROM settings WHERE key = 'bracket_state'), 'none') <> 'none' THEN
        RAISE EXCEPTION 'Регистрация закрыта' USING ERRCODE = 'EC035';
    END IF;
    SELECT value::int INTO v_max FROM settings WHERE key = 'max_teams';
    SELECT count(*) INTO v_total FROM teams;
    IF to_regclass('waitlist') IS NOT NULL AND EXISTS (SELECT 1 FROM waitlist w WHERE w.tg_id = p_tg_id) THEN
        RAISE EXCEPTION 'Вы уже в листе ожидания' USING ERRCODE = 'EC007';
    END IF;
    -- очередь резерва не пуста — новые заявки идут за ней, а не на освободившееся место
    IF v_total >= v_max OR (to_regclass('waitlist') IS NOT NULL AND EXISTS (SELECT 1 FROM waitlist)) THEN
        RAISE EXCEPTION 'Все места заняты' USING ERRCODE = 'EC001';
    END IF;
    IF EXISTS (SELECT 1 FROM teams t WHERE lower(btrim(t.team_name)) = lower(v_name)) THEN
        RAISE EXCEPTION 'Команда с таким названием уже есть' USING ERRCODE = 'EC002';
    END IF;
    IF EXISTS (SELECT 1 FROM teams t WHERE t.tg_id = p_tg_id) THEN
        RAISE EXCEPTION 'Вы уже зарегистрировали команду' USING ERRCODE = 'EC003';
    END IF;
    INSERT INTO teams (team_name, captain, contact, players, tg_id, tg_username)
    VALUES (v_name, btrim(p_captain), btrim(p_contact), p_players, p_tg_id, NULLIF(p_tg_username, ''));
    place := v_total + 1;
    total := v_total + 1;
    max_teams := v_max;
    RETURN NEXT;
END $$;

-- Удаление: возвращает Telegram ID удалённой команды или NULL.
CREATE OR REPLACE FUNCTION delete_team(p_id bigint)
RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v_tg bigint;
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    IF COALESCE((SELECT value FROM settings WHERE key = 'bracket_state'), 'none') = 'locked' THEN
        RAISE EXCEPTION 'Сетка закреплена: удалять команды нельзя' USING ERRCODE = 'EC030';
    END IF;
    -- черновик сетки становится неверным без команды: удаляем его
    IF EXISTS (SELECT 1 FROM teams WHERE id = p_id) THEN
        DELETE FROM matches;
        UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
    END IF;
    DELETE FROM teams WHERE id = p_id RETURNING tg_id INTO v_tg;
    RETURN v_tg;
END $$;

-- Лимит команд: 1..1000, иначе EC004. Уже зарегистрированных не трогает.
CREATE OR REPLACE FUNCTION set_max_teams(p_n int)
RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF p_n IS NULL OR p_n < 1 OR p_n > 1000 THEN
        RAISE EXCEPTION 'Лимит должен быть от 1 до 1000' USING ERRCODE = 'EC004';
    END IF;
    PERFORM pg_advisory_xact_lock(4242);
    UPDATE settings SET value = p_n::text WHERE key = 'max_teams';
    RETURN p_n;
END $$;

CREATE OR REPLACE FUNCTION tournament_status()
RETURNS TABLE (taken int, max_teams int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT (SELECT count(*)::int FROM teams),
           (SELECT value::int FROM settings WHERE key = 'max_teams');
$$;

-- Список с номером места и датой по Ташкенту. checked_in — время отметки на чек-ине (или NULL).
ALTER TABLE teams ADD COLUMN IF NOT EXISTS checked_in_at timestamptz;
-- Язык капитана для сообщений бота: ru или uz.
ALTER TABLE teams ADD COLUMN IF NOT EXISTS lang text NOT NULL DEFAULT 'ru' CHECK (lang IN ('ru', 'uz'));
DROP FUNCTION IF EXISTS list_teams();
CREATE FUNCTION list_teams()
RETURNS TABLE (id bigint, place int, created text, team_name text, captain text,
               contact text, players jsonb, tg_id bigint, tg_username text, checked_in text, lang text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT t.id, (row_number() OVER (ORDER BY t.id))::int,
           to_char(t.created_at AT TIME ZONE 'Asia/Tashkent', 'DD.MM.YYYY HH24:MI'),
           t.team_name, t.captain, t.contact, t.players, t.tg_id, t.tg_username,
           to_char(t.checked_in_at AT TIME ZONE 'Asia/Tashkent', 'HH24:MI'), t.lang
    FROM teams t ORDER BY t.id;
$$;

-- Роль приложения с минимальными правами: только вызов функций выше и чтение.
-- Пароль и право входа задаются отдельно (см. README): ALTER ROLE exotic_app LOGIN PASSWORD '...';
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'exotic_app') THEN
        CREATE ROLE exotic_app NOLOGIN;
    END IF;
END $$;

REVOKE ALL ON teams, settings FROM PUBLIC;
REVOKE ALL ON SEQUENCE teams_id_seq FROM PUBLIC;
REVOKE ALL ON FUNCTION register_team(text, text, text, jsonb, bigint, text),
                       delete_team(bigint), set_max_teams(int),
                       tournament_status(), list_teams() FROM PUBLIC;

DO $$ BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO exotic_app', current_database());
END $$;
GRANT USAGE ON SCHEMA public TO exotic_app;
GRANT SELECT ON teams TO exotic_app;
GRANT EXECUTE ON FUNCTION register_team(text, text, text, jsonb, bigint, text),
                          delete_team(bigint), set_max_teams(int),
                          tournament_status(), list_teams() TO exotic_app;

-- =====================================================================
-- Администраторы, коды подтверждения из Telegram, журнал действий.
-- Ошибки: EC020 нужен главный админ, EC021 нельзя над собой, EC022 логин занят, EC023 нет такого.
-- =====================================================================

CREATE TABLE IF NOT EXISTS admins (
    id              bigserial PRIMARY KEY,
    login           text    NOT NULL CHECK (login ~ '^[a-z0-9_.-]{3,32}$'),
    pw_hash         text    NOT NULL,
    is_owner        boolean NOT NULL DEFAULT false,
    active          boolean NOT NULL DEFAULT true,
    tg_chat_id      bigint,
    twofa           boolean NOT NULL DEFAULT false,
    session_version int     NOT NULL DEFAULT 1,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT admins_twofa_needs_chat CHECK (NOT twofa OR tg_chat_id IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS admins_login_uniq ON admins (login);
ALTER TABLE admins ADD COLUMN IF NOT EXISTS is_judge boolean NOT NULL DEFAULT false;
-- Старший админ: всё, что у главного, кроме управления админами.
ALTER TABLE admins ADD COLUMN IF NOT EXISTS is_senior boolean NOT NULL DEFAULT false;
CREATE UNIQUE INDEX IF NOT EXISTS admins_one_owner ON admins (is_owner) WHERE is_owner;

CREATE TABLE IF NOT EXISTS admin_codes (
    admin_id   bigint PRIMARY KEY REFERENCES admins(id) ON DELETE CASCADE,
    purpose    text   NOT NULL,
    code_hash  text   NOT NULL,
    chat_id    bigint,
    expires_at timestamptz NOT NULL,
    attempts   int    NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS audit_log (
    id      bigserial PRIMARY KEY,
    at      timestamptz NOT NULL DEFAULT now(),
    actor   text NOT NULL,
    action  text NOT NULL,
    details text NOT NULL DEFAULT ''
);

CREATE OR REPLACE FUNCTION _require_owner(p_actor bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM admins WHERE id = p_actor AND is_owner AND active) THEN
        RAISE EXCEPTION 'Это может только главный администратор' USING ERRCODE = 'EC020';
    END IF;
END $$;

CREATE OR REPLACE FUNCTION _require_senior(p_actor bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM admins WHERE id = p_actor AND (is_owner OR is_senior) AND active) THEN
        RAISE EXCEPTION 'Это может только главный или старший администратор' USING ERRCODE = 'EC020';
    END IF;
END $$;

CREATE OR REPLACE FUNCTION admin_bootstrap(p_login text, p_hash text, p_reset_2fa boolean,
                                           p_reset_password boolean) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(4243);
    IF NOT EXISTS (SELECT 1 FROM admins WHERE is_owner) THEN
        INSERT INTO admins (login, pw_hash, is_owner) VALUES (lower(btrim(p_login)), p_hash, true);
        RETURN;
    END IF;
    IF p_reset_2fa THEN
        UPDATE admins SET twofa = false, tg_chat_id = NULL, session_version = session_version + 1
        WHERE is_owner;
    END IF;
    IF p_reset_password THEN
        UPDATE admins SET pw_hash = p_hash, active = true, session_version = session_version + 1
        WHERE is_owner;
    END IF;
END $$;

-- Набор колонок дополнен is_judge, поэтому функции пересоздаются (права выдаются ниже).
DROP FUNCTION IF EXISTS admin_by_login(text);
DROP FUNCTION IF EXISTS admin_by_id(bigint);
DROP FUNCTION IF EXISTS admin_list();

CREATE FUNCTION admin_by_login(p_login text)
RETURNS TABLE (id bigint, login text, pw_hash text, is_owner boolean, active boolean,
               tg_chat_id bigint, twofa boolean, session_version int, is_judge boolean, is_senior boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT a.id, a.login, a.pw_hash, a.is_owner, a.active, a.tg_chat_id, a.twofa, a.session_version, a.is_judge,
           a.is_senior
    FROM admins a WHERE a.login = lower(btrim(p_login));
$$;

CREATE FUNCTION admin_by_id(p_id bigint)
RETURNS TABLE (id bigint, login text, is_owner boolean, active boolean,
               tg_chat_id bigint, twofa boolean, session_version int, is_judge boolean, is_senior boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT a.id, a.login, a.is_owner, a.active, a.tg_chat_id, a.twofa, a.session_version, a.is_judge, a.is_senior
    FROM admins a WHERE a.id = p_id;
$$;

CREATE FUNCTION admin_list()
RETURNS TABLE (id bigint, login text, is_owner boolean, active boolean, twofa boolean,
               created text, is_judge boolean, is_senior boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT a.id, a.login, a.is_owner, a.active, a.twofa,
           to_char(a.created_at AT TIME ZONE 'Asia/Tashkent', 'DD.MM.YYYY HH24:MI'), a.is_judge, a.is_senior
    FROM admins a ORDER BY a.is_owner DESC, a.id;
$$;

CREATE OR REPLACE FUNCTION admin_create(p_actor bigint, p_login text, p_hash text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v_id bigint;
BEGIN
    PERFORM _require_owner(p_actor);
    IF EXISTS (SELECT 1 FROM admins WHERE login = lower(btrim(p_login))) THEN
        RAISE EXCEPTION 'Такой логин уже есть' USING ERRCODE = 'EC022';
    END IF;
    INSERT INTO admins (login, pw_hash) VALUES (lower(btrim(p_login)), p_hash) RETURNING id INTO v_id;
    RETURN v_id;
END $$;

CREATE OR REPLACE FUNCTION admin_update(p_actor bigint, p_id bigint, p_login text, p_hash text,
                                        p_active boolean, p_reset_2fa boolean) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM _require_owner(p_actor);
    IF NOT EXISTS (SELECT 1 FROM admins WHERE id = p_id) THEN
        RAISE EXCEPTION 'Администратор не найден' USING ERRCODE = 'EC023';
    END IF;
    IF p_id = p_actor AND p_active IS FALSE THEN
        RAISE EXCEPTION 'Нельзя отключить самого себя' USING ERRCODE = 'EC021';
    END IF;
    IF p_login IS NOT NULL AND EXISTS (SELECT 1 FROM admins
                                       WHERE login = lower(btrim(p_login)) AND id <> p_id) THEN
        RAISE EXCEPTION 'Такой логин уже есть' USING ERRCODE = 'EC022';
    END IF;
    UPDATE admins SET
        login = COALESCE(lower(btrim(p_login)), login),
        pw_hash = COALESCE(p_hash, pw_hash),
        active = COALESCE(p_active, active),
        twofa = CASE WHEN p_reset_2fa THEN false ELSE twofa END,
        tg_chat_id = CASE WHEN p_reset_2fa THEN NULL ELSE tg_chat_id END,
        session_version = session_version
            + CASE WHEN p_hash IS NOT NULL OR p_active IS FALSE OR p_reset_2fa THEN 1 ELSE 0 END
    WHERE id = p_id;
END $$;

CREATE OR REPLACE FUNCTION admin_delete(p_actor bigint, p_id bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM _require_owner(p_actor);
    IF p_id = p_actor THEN
        RAISE EXCEPTION 'Нельзя удалить самого себя' USING ERRCODE = 'EC021';
    END IF;
    DELETE FROM admins WHERE id = p_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Администратор не найден' USING ERRCODE = 'EC023';
    END IF;
END $$;

CREATE OR REPLACE FUNCTION admin_set_password(p_id bigint, p_hash text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE admins SET pw_hash = p_hash, session_version = session_version + 1 WHERE id = p_id;
$$;

CREATE OR REPLACE FUNCTION admin_set_2fa(p_id bigint, p_enabled boolean, p_chat_id bigint) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE admins SET twofa = p_enabled,
                      tg_chat_id = CASE WHEN p_enabled THEN p_chat_id ELSE NULL END,
                      session_version = session_version + 1
    WHERE id = p_id;
$$;

CREATE OR REPLACE FUNCTION admin_logout(p_id bigint) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE admins SET session_version = session_version + 1 WHERE id = p_id;
$$;

CREATE OR REPLACE FUNCTION code_issue(p_admin bigint, p_purpose text, p_hash text,
                                      p_chat_id bigint, p_ttl int) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    INSERT INTO admin_codes (admin_id, purpose, code_hash, chat_id, expires_at, attempts)
    VALUES (p_admin, p_purpose, p_hash, p_chat_id, now() + make_interval(secs => p_ttl), 0)
    ON CONFLICT (admin_id) DO UPDATE SET purpose = EXCLUDED.purpose, code_hash = EXCLUDED.code_hash,
        chat_id = EXCLUDED.chat_id, expires_at = EXCLUDED.expires_at, attempts = 0;
$$;

-- Проверка кода. Возвращает статус, а не бросает ошибку: исключение откатило бы счётчик попыток.
-- status: ok | wrong | exhausted (5 неверных, код удалён) | missing (нет, истёк или другая цель).
CREATE OR REPLACE FUNCTION code_check(p_admin bigint, p_purpose text, p_hash text,
                                      OUT status text, OUT chat_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE c admin_codes;
BEGIN
    SELECT * INTO c FROM admin_codes WHERE admin_id = p_admin FOR UPDATE;
    IF NOT FOUND OR c.purpose <> p_purpose OR c.expires_at < now() THEN
        status := 'missing'; RETURN;
    END IF;
    IF c.code_hash = p_hash THEN
        DELETE FROM admin_codes WHERE admin_id = p_admin;
        status := 'ok'; chat_id := c.chat_id; RETURN;
    END IF;
    IF c.attempts + 1 >= 5 THEN
        DELETE FROM admin_codes WHERE admin_id = p_admin;
        status := 'exhausted'; RETURN;
    END IF;
    UPDATE admin_codes SET attempts = attempts + 1 WHERE admin_id = p_admin;
    status := 'wrong';
END $$;

CREATE OR REPLACE FUNCTION audit_add(p_actor text, p_action text, p_details text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    INSERT INTO audit_log (actor, action, details) VALUES (p_actor, p_action, left(COALESCE(p_details, ''), 500));
$$;

CREATE OR REPLACE FUNCTION audit_list(p_limit int)
RETURNS TABLE (at text, actor text, action text, details text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT to_char(l.at AT TIME ZONE 'Asia/Tashkent', 'DD.MM.YYYY HH24:MI'), l.actor, l.action, l.details
    FROM audit_log l ORDER BY l.id DESC LIMIT LEAST(GREATEST(p_limit, 1), 500);
$$;

REVOKE ALL ON admins, admin_codes, audit_log FROM PUBLIC;
REVOKE ALL ON SEQUENCE admins_id_seq, audit_log_id_seq FROM PUBLIC;
REVOKE ALL ON FUNCTION _require_owner(bigint), _require_senior(bigint),
    admin_bootstrap(text, text, boolean, boolean), admin_by_login(text), admin_by_id(bigint),
    admin_list(), admin_create(bigint, text, text),
    admin_update(bigint, bigint, text, text, boolean, boolean), admin_delete(bigint, bigint),
    admin_set_password(bigint, text), admin_set_2fa(bigint, boolean, bigint), admin_logout(bigint),
    code_issue(bigint, text, text, bigint, int), code_check(bigint, text, text),
    audit_add(text, text, text), audit_list(int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION
    admin_bootstrap(text, text, boolean, boolean), admin_by_login(text), admin_by_id(bigint),
    admin_list(), admin_create(bigint, text, text),
    admin_update(bigint, bigint, text, text, boolean, boolean), admin_delete(bigint, bigint),
    admin_set_password(bigint, text), admin_set_2fa(bigint, boolean, bigint), admin_logout(bigint),
    code_issue(bigint, text, text, bigint, int), code_check(bigint, text, text),
    audit_add(text, text, text), audit_list(int) TO exotic_app;


-- =====================================================================
-- Закрытие регистрации и сетка на вылет.
-- EC030 сетка закреплена, EC031 меньше 2 команд, EC032 сначала закройте регистрацию,
-- EC033 матч не готов / команда не из матча / победитель уже есть, EC034 отменить нельзя,
-- EC035 регистрация закрыта, EC036 сетка не собрана или не закреплена, EC037 черновик изменился.
-- =====================================================================

CREATE OR REPLACE FUNCTION _bracket_state() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT COALESCE((SELECT value FROM settings WHERE key = 'bracket_state'), 'none');
$$;

CREATE OR REPLACE FUNCTION bracket_state() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT _bracket_state();
$$;

CREATE OR REPLACE FUNCTION tournament_info()
RETURNS TABLE (taken int, max_teams int, registration_open boolean, bracket_state text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT (SELECT count(*)::int FROM teams),
           (SELECT value::int FROM settings WHERE key = 'max_teams'),
           COALESCE((SELECT value FROM settings WHERE key = 'registration_open'), '1') = '1',
           _bracket_state();
$$;

CREATE OR REPLACE FUNCTION set_registration(p_open boolean) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    IF p_open AND _bracket_state() = 'locked' THEN
        RAISE EXCEPTION 'Сетка закреплена: открыть регистрацию нельзя' USING ERRCODE = 'EC030';
    END IF;
    IF p_open AND _bracket_state() = 'draft' THEN
        DELETE FROM matches;
        UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
    END IF;
    UPDATE settings SET value = CASE WHEN p_open THEN '1' ELSE '0' END WHERE key = 'registration_open';
    RETURN _bracket_state();
END $$;

-- Записать команду в слот следующего матча (или убрать, если p_team IS NULL).
CREATE OR REPLACE FUNCTION _feed_next(p_round int, p_slot int, p_team bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF p_slot % 2 = 0 THEN
        UPDATE matches SET team_a = p_team WHERE round = p_round + 1 AND slot = p_slot / 2;
    ELSE
        UPDATE matches SET team_b = p_team WHERE round = p_round + 1 AND slot = p_slot / 2;
    END IF;
END $$;

-- Проигравший полуфинала идёт в матч за 3-е место: последний раунд, слот 1 (если такой матч есть).
CREATE OR REPLACE FUNCTION _feed_third(p_round int, p_slot int, p_team bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF p_round <> (SELECT max(round) FROM matches) - 1 THEN
        RETURN;
    END IF;
    IF p_slot % 2 = 0 THEN
        UPDATE matches SET team_a = p_team WHERE round = p_round + 1 AND slot = 1;
    ELSE
        UPDATE matches SET team_b = p_team WHERE round = p_round + 1 AND slot = 1;
    END IF;
END $$;

-- Собрать или перемешать черновик сетки: случайные пары и случайные пропуски.
CREATE OR REPLACE FUNCTION bracket_build() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_teams bigint[];
    v_n int;
    v_size int := 2;
    v_rounds int := 1;
    v_byes int[];
    v_i int := 1;
    v_slot int;
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    IF _bracket_state() = 'locked' THEN
        RAISE EXCEPTION 'Сетка закреплена: перемешивать нельзя' USING ERRCODE = 'EC030';
    END IF;
    IF COALESCE((SELECT value FROM settings WHERE key = 'registration_open'), '1') = '1' THEN
        RAISE EXCEPTION 'Сначала закройте регистрацию' USING ERRCODE = 'EC032';
    END IF;
    SELECT array_agg(id ORDER BY random()) INTO v_teams FROM teams;
    v_n := COALESCE(array_length(v_teams, 1), 0);
    IF v_n < 2 THEN
        RAISE EXCEPTION 'Для сетки нужно хотя бы 2 команды' USING ERRCODE = 'EC031';
    END IF;
    WHILE v_size < v_n LOOP
        v_size := v_size * 2;
        v_rounds := v_rounds + 1;
    END LOOP;

    DELETE FROM matches;
    FOR r IN 1..v_rounds LOOP
        INSERT INTO matches (round, slot)
        SELECT r, s FROM generate_series(0, v_size / (2 ^ r)::int - 1) s;
    END LOOP;
    -- матч за 3-е место: проигравшие в полуфиналах (нужно хотя бы 4 команды, иначе в полуфинале пропуск)
    IF v_n >= 4 THEN
        INSERT INTO matches (round, slot) VALUES (v_rounds, 1);
    END IF;

    -- случайные матчи первого раунда получают пропуск (не больше одного на матч)
    SELECT COALESCE(array_agg(s), '{}') INTO v_byes FROM (
        SELECT s FROM generate_series(0, v_size / 2 - 1) s ORDER BY random() LIMIT v_size - v_n
    ) t;
    FOR v_slot IN 0..(v_size / 2 - 1) LOOP
        IF v_slot = ANY (v_byes) THEN
            UPDATE matches SET team_a = v_teams[v_i], winner = v_teams[v_i]
            WHERE round = 1 AND slot = v_slot;
            PERFORM _feed_next(1, v_slot, v_teams[v_i]);
            v_i := v_i + 1;
        ELSE
            UPDATE matches SET team_a = v_teams[v_i], team_b = v_teams[v_i + 1]
            WHERE round = 1 AND slot = v_slot;
            v_i := v_i + 2;
        END IF;
    END LOOP;
    UPDATE settings SET value = 'draft' WHERE key = 'bracket_state';
END $$;

DROP FUNCTION IF EXISTS bracket_lock();
-- Закрепить можно только тот черновик, который админ видел: p_token = max(id) его матчей
-- (каждое перемешивание создаёт новые id). Иначе EC037.
CREATE OR REPLACE FUNCTION bracket_lock(p_token text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    IF _bracket_state() = 'locked' THEN
        RAISE EXCEPTION 'Сетка уже закреплена' USING ERRCODE = 'EC030';
    END IF;
    IF _bracket_state() <> 'draft' THEN
        RAISE EXCEPTION 'Сначала соберите сетку' USING ERRCODE = 'EC036';
    END IF;
    IF p_token IS DISTINCT FROM (SELECT max(id)::text FROM matches) THEN
        RAISE EXCEPTION 'Сетку только что перемешали — проверьте новый вариант' USING ERRCODE = 'EC037';
    END IF;
    UPDATE settings SET value = 'locked' WHERE key = 'bracket_state';
END $$;

CREATE OR REPLACE FUNCTION bracket_get()
RETURNS TABLE (id bigint, round int, slot int, team_a bigint, team_a_name text,
               team_b bigint, team_b_name text, winner bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT m.id, m.round, m.slot, m.team_a, a.team_name, m.team_b, b.team_name, m.winner
    FROM matches m
    LEFT JOIN teams a ON a.id = m.team_a
    LEFT JOIN teams b ON b.id = m.team_b
    ORDER BY m.round, m.slot;
$$;

DROP FUNCTION IF EXISTS match_win(bigint, bigint);
-- Счёт матча (у победителя больше) и ссылка на пост с результатом в канале «чат:сообщение».
ALTER TABLE matches ADD COLUMN IF NOT EXISTS decided_at timestamptz;   -- когда отмечен победитель (срок апелляции)
ALTER TABLE matches ADD COLUMN IF NOT EXISTS alert_tp text;            -- напоминание админам «10 минут — ТП?»
-- «Соперник определился»: уже известные пары при обновлении не рассылаем заново.
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_name = 'matches' AND column_name = 'opponent_sent') THEN
        ALTER TABLE matches ADD COLUMN opponent_sent text;
        UPDATE matches SET opponent_sent = COALESCE(team_a::text, '') || ':' || COALESCE(team_b::text, '');
    END IF;
END $$;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS score_a smallint;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS score_b smallint;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS post_ref text;

CREATE OR REPLACE FUNCTION match_win(p_match bigint, p_team bigint, p_technical boolean DEFAULT false)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE m matches;
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    IF _bracket_state() <> 'locked' THEN
        RAISE EXCEPTION 'Сначала закрепите сетку' USING ERRCODE = 'EC036';
    END IF;
    SELECT * INTO m FROM matches WHERE id = p_match;
    IF NOT FOUND OR m.team_a IS NULL OR m.team_b IS NULL THEN
        RAISE EXCEPTION 'В матче ещё нет обеих команд' USING ERRCODE = 'EC033';
    END IF;
    IF m.winner IS NOT NULL THEN
        RAISE EXCEPTION 'Победитель уже отмечен' USING ERRCODE = 'EC033';
    END IF;
    IF p_team IS DISTINCT FROM m.team_a AND p_team IS DISTINCT FROM m.team_b THEN
        RAISE EXCEPTION 'Этой команды нет в матче' USING ERRCODE = 'EC033';
    END IF;
    -- если «отменён» ещё не ушёл, капитаны получат сначала его, потом новый результат
    UPDATE matches SET winner = p_team, technical = COALESCE(p_technical, false), decided_at = now(),
                       result_sent = CASE WHEN result_sent = 'undo' THEN 'undo' ELSE NULL END
    WHERE id = p_match;
    PERFORM _feed_next(m.round, m.slot, p_team);
    PERFORM _feed_third(m.round, m.slot, CASE WHEN p_team = m.team_a THEN m.team_b ELSE m.team_a END);
END $$;

CREATE OR REPLACE FUNCTION match_undo(p_match bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE m matches; nxt matches;
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    IF _bracket_state() <> 'locked' THEN
        RAISE EXCEPTION 'Сначала закрепите сетку' USING ERRCODE = 'EC036';
    END IF;
    SELECT * INTO m FROM matches WHERE id = p_match;
    IF NOT FOUND OR m.winner IS NULL OR m.team_a IS NULL OR m.team_b IS NULL THEN
        RAISE EXCEPTION 'Здесь нечего отменять' USING ERRCODE = 'EC034';
    END IF;
    SELECT * INTO nxt FROM matches WHERE round = m.round + 1 AND slot = m.slot / 2;
    IF FOUND AND nxt.winner IS NOT NULL THEN
        RAISE EXCEPTION 'Следующий матч уже сыгран — сначала отмените его' USING ERRCODE = 'EC034';
    END IF;
    IF FOUND AND (nxt.starts_at IS NOT NULL OR nxt.lobby_code IS NOT NULL) THEN
        RAISE EXCEPTION 'Следующему матчу уже назначены время или лобби — сначала снимите их' USING ERRCODE = 'EC034';
    END IF;
    IF m.round = (SELECT max(round) FROM matches) - 1 THEN
        SELECT * INTO nxt FROM matches WHERE round = m.round + 1 AND slot = 1;
        IF FOUND AND (nxt.winner IS NOT NULL OR nxt.starts_at IS NOT NULL OR nxt.lobby_code IS NOT NULL) THEN
            RAISE EXCEPTION 'Матч за 3-е место уже сыгран или запланирован — сначала отмените его результат, время и лобби'
                USING ERRCODE = 'EC034';
        END IF;
    END IF;
    UPDATE matches SET winner = NULL, technical = false, score_a = NULL, score_b = NULL, post_ref = NULL, decided_at = NULL,
                       result_sent = CASE WHEN result_sent IN ('ok', 'undo') THEN 'undo' ELSE NULL END
    WHERE id = p_match;
    PERFORM _feed_next(m.round, m.slot, NULL);
    PERFORM _feed_third(m.round, m.slot, NULL);
END $$;

-- Регистрации по дням (по Ташкенту) за последние p_days дней, включая дни без заявок.
CREATE OR REPLACE FUNCTION registrations_by_day(p_days int)
RETURNS TABLE (day text, n int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT to_char(d, 'DD.MM'), COALESCE(c.n, 0)::int
    FROM generate_series((now() AT TIME ZONE 'Asia/Tashkent')::date - (LEAST(GREATEST(p_days, 1), 90) - 1),
                         (now() AT TIME ZONE 'Asia/Tashkent')::date, interval '1 day') d
    LEFT JOIN (SELECT (created_at AT TIME ZONE 'Asia/Tashkent')::date AS dd, count(*) AS n
               FROM teams GROUP BY 1) c ON c.dd = d::date
    ORDER BY d;
$$;

REVOKE ALL ON matches FROM PUBLIC;
REVOKE ALL ON SEQUENCE matches_id_seq FROM PUBLIC;
REVOKE ALL ON FUNCTION _bracket_state(), _feed_next(int, int, bigint), _feed_third(int, int, bigint), bracket_state(),
    tournament_info(), set_registration(boolean), bracket_build(), bracket_lock(text), bracket_get(),
    match_undo(bigint), registrations_by_day(int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION bracket_state(), tournament_info(), set_registration(boolean),
    bracket_build(), bracket_lock(text), bracket_get(), match_undo(bigint),
    registrations_by_day(int) TO exotic_app;


-- =====================================================================
-- Каналы для подписки, расписание матчей, лобби и очередь уведомлений капитанам.
-- EC040 неизвестная настройка, EC041 время в прошлом или дальше чем через год.
-- =====================================================================

-- Канал спонсора: по умолчанию HellDrinkersTV, админ может сменить или очистить.
INSERT INTO settings (key, value) VALUES ('youtube_sponsor', 'https://www.youtube.com/@HellDrinkersTV')
ON CONFLICT (key) DO NOTHING;

-- Набор колонок изменился, поэтому функцию пересоздаём (права выдаются ниже заново).
DROP FUNCTION IF EXISTS get_settings();
CREATE FUNCTION get_settings() RETURNS TABLE (tg_channel text, youtube_url text, youtube_sponsor text,
                                              checkin_open text, post_channel text, streamer_mode text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT COALESCE((SELECT value FROM settings WHERE key = 'tg_channel'), ''),
           COALESCE((SELECT value FROM settings WHERE key = 'youtube_url'), ''),
           COALESCE((SELECT value FROM settings WHERE key = 'youtube_sponsor'), ''),
           COALESCE((SELECT value FROM settings WHERE key = 'checkin_open'), '0'),
           COALESCE((SELECT value FROM settings WHERE key = 'post_channel'), ''),
           COALESCE((SELECT value FROM settings WHERE key = 'streamer_mode'), '0');
$$;

CREATE OR REPLACE FUNCTION set_setting(p_key text, p_value text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF p_key NOT IN ('tg_channel', 'youtube_url', 'youtube_sponsor', 'post_channel', 'streamer_mode',
                     'rules_ru', 'rules_uz', 'prize_1', 'prize_2', 'prize_3', 'podium_ref', 'rules_file',
                     'captain_group') THEN
        RAISE EXCEPTION 'Неизвестная настройка' USING ERRCODE = 'EC040';
    END IF;
    -- правила — длинный текст (лимит сообщения Telegram ~4096), остальное — до 200 символов
    INSERT INTO settings (key, value)
    VALUES (p_key, left(COALESCE(p_value, ''), CASE WHEN p_key IN ('rules_ru', 'rules_uz') THEN 3500
                                                     WHEN p_key = 'rules_file' THEN 400 ELSE 200 END))
    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
END $$;

CREATE OR REPLACE FUNCTION _require_ready_match(p_match bigint) RETURNS matches
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE m matches;
BEGIN
    IF _bracket_state() <> 'locked' THEN
        RAISE EXCEPTION 'Сначала закрепите сетку' USING ERRCODE = 'EC036';
    END IF;
    SELECT * INTO m FROM matches WHERE id = p_match;
    IF NOT FOUND OR m.team_a IS NULL OR m.team_b IS NULL THEN
        RAISE EXCEPTION 'В матче ещё нет обеих команд' USING ERRCODE = 'EC033';
    END IF;
    RETURN m;
END $$;

-- Назначить (или снять, p_starts = NULL) время матча. Перенос шлёт новое время и новое напоминание.
CREATE OR REPLACE FUNCTION _require_open_match(p_match bigint, p_when timestamptz) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE m matches := _require_ready_match(p_match);
BEGIN
    IF m.winner IS NOT NULL THEN
        RAISE EXCEPTION 'Матч уже сыгран' USING ERRCODE = 'EC033';
    END IF;
    IF p_when IS NOT NULL AND (p_when < now() - interval '5 minutes' OR p_when > now() + interval '1 year') THEN
        RAISE EXCEPTION 'Время должно быть в будущем (в пределах года)' USING ERRCODE = 'EC041';
    END IF;
END $$;

CREATE OR REPLACE FUNCTION match_schedule(p_match bigint, p_starts timestamptz) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    PERFORM _require_open_match(p_match, p_starts);
    UPDATE matches SET starts_at = p_starts,
        time_sent = NULL,
        reminder_sent = CASE WHEN p_starts IS NULL OR p_starts - now() < interval '65 minutes'
                             THEN 'skip' ELSE NULL END
    WHERE id = p_match;
END $$;

-- Код лобби (NULL — снять), судья необязателен, p_at — когда отправить (NULL — сразу).
CREATE OR REPLACE FUNCTION match_lobby(p_match bigint, p_code text, p_referee text, p_at timestamptz)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    PERFORM _require_open_match(p_match, p_at);
    UPDATE matches SET lobby_code = NULLIF(btrim(p_code), ''), referee = NULLIF(btrim(p_referee), ''),
                       lobby_at = p_at, lobby_sent = NULL
    WHERE id = p_match;
END $$;

-- Повторить отправку (после «не доставлено»).
CREATE OR REPLACE FUNCTION match_resend(p_match bigint, p_kind text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE matches SET
        time_sent   = CASE WHEN p_kind = 'time'   THEN NULL ELSE time_sent END,
        lobby_sent  = CASE WHEN p_kind = 'lobby'  THEN NULL ELSE lobby_sent END,
        result_sent = CASE WHEN p_kind = 'result' AND winner IS NOT NULL THEN NULL ELSE result_sent END
    WHERE id = p_match;
$$;

-- Отпечаток того, о чём сообщение: отметку «отправлено» пишем, только если с тех пор ничего не поменяли.
CREATE OR REPLACE FUNCTION _notify_fp(m matches, p_kind text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE p_kind
        WHEN 'time'     THEN COALESCE(m.starts_at::text, '')
        WHEN 'reminder' THEN COALESCE(m.starts_at::text, '')
        WHEN 'lobby'    THEN COALESCE(m.lobby_code, '') || '|' || COALESCE(m.referee, '') || '|' || COALESCE(m.lobby_at::text, '')
        WHEN 'result'   THEN COALESCE(m.winner::text, '') || '|' || m.technical::text
        WHEN 'cancel'   THEN COALESCE(m.result_sent, '')
        WHEN 'opponent' THEN COALESCE(m.team_a::text, '') || ':' || COALESCE(m.team_b::text, '')
    END;
$$;

-- Матчи, по которым есть что отправить. Номер матча — порядок в сетке.
DROP FUNCTION IF EXISTS notify_queue();
CREATE FUNCTION notify_queue()
RETURNS TABLE (match_id bigint, match_no int, round int, total_rounds int,
               team_a_name text, team_b_name text, cap_a bigint, cap_b bigint,
               winner_name text, technical boolean, starts_at timestamptz,
               lobby_code text, referee text, lobby_at timestamptz,
               time_sent text, reminder_sent text, lobby_sent text, result_sent text,
               fp_time text, fp_lobby text, fp_result text, fp_cancel text, is_third boolean,
               lang_a text, lang_b text, opponent_sent text, fp_opponent text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH numbered AS (
        SELECT m, (row_number() OVER (ORDER BY m.round, m.slot))::int AS no,
               (SELECT max(x.round) FROM matches x)::int AS total
        FROM matches m
    )
    SELECT (n.m).id, n.no, (n.m).round, n.total, a.team_name, b.team_name, a.tg_id, b.tg_id,
           w.team_name, (n.m).technical, (n.m).starts_at, (n.m).lobby_code, (n.m).referee, (n.m).lobby_at,
           (n.m).time_sent, (n.m).reminder_sent, (n.m).lobby_sent, (n.m).result_sent,
           _notify_fp(n.m, 'time'), _notify_fp(n.m, 'lobby'), _notify_fp(n.m, 'result'), _notify_fp(n.m, 'cancel'),
           ((n.m).round = n.total AND (n.m).slot = 1), a.lang, b.lang,
           (n.m).opponent_sent, _notify_fp(n.m, 'opponent')
    FROM numbered n
    JOIN teams a ON a.id = (n.m).team_a
    JOIN teams b ON b.id = (n.m).team_b
    LEFT JOIN teams w ON w.id = (n.m).winner
    WHERE _bracket_state() = 'locked' AND (
          ((n.m).winner IS NULL AND (n.m).opponent_sent IS DISTINCT FROM _notify_fp(n.m, 'opponent')) OR
          ((n.m).starts_at IS NOT NULL AND (n.m).time_sent IS NULL)
       OR ((n.m).starts_at IS NOT NULL AND (n.m).reminder_sent IS NULL)
       OR ((n.m).lobby_code IS NOT NULL AND (n.m).lobby_sent IS NULL)
       OR ((n.m).winner IS NOT NULL AND (n.m).result_sent IS NULL)
       OR (n.m).result_sent = 'undo')
    ORDER BY (n.m).round, (n.m).slot;
$$;

DROP FUNCTION IF EXISTS notify_mark(bigint, text, text);
CREATE OR REPLACE FUNCTION notify_mark(p_match bigint, p_kind text, p_status text, p_fp text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE matches m SET
        time_sent     = CASE WHEN p_kind = 'time'     THEN p_status ELSE m.time_sent END,
        reminder_sent = CASE WHEN p_kind = 'reminder' THEN p_status ELSE m.reminder_sent END,
        lobby_sent    = CASE WHEN p_kind = 'lobby'    THEN p_status ELSE m.lobby_sent END,
        result_sent   = CASE WHEN p_kind = 'result'   THEN p_status
                             WHEN p_kind = 'cancel'   THEN NULL ELSE m.result_sent END,
        opponent_sent = CASE WHEN p_kind = 'opponent' THEN p_fp ELSE m.opponent_sent END
    WHERE m.id = p_match AND _notify_fp(m, p_kind) IS NOT DISTINCT FROM p_fp;
$$;

-- Полная сетка для админки и страниц: расписание, ТП, статусы доставки.
-- Набор колонок дополнен счётом и постом — функция пересоздаётся (права выдаются ниже).
DROP FUNCTION IF EXISTS bracket_full();
CREATE FUNCTION bracket_full()
RETURNS TABLE (id bigint, round int, slot int, team_a bigint, team_a_name text,
               team_b bigint, team_b_name text, winner bigint, technical boolean,
               starts_at timestamptz, lobby_code text, referee text, lobby_at timestamptz,
               time_sent text, reminder_sent text, lobby_sent text, result_sent text,
               score_a smallint, score_b smallint, post_ref text, decided_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT m.id, m.round, m.slot, m.team_a, a.team_name, m.team_b, b.team_name, m.winner,
           m.technical, m.starts_at, m.lobby_code, m.referee, m.lobby_at,
           m.time_sent, m.reminder_sent, m.lobby_sent, m.result_sent, m.score_a, m.score_b, m.post_ref, m.decided_at
    FROM matches m
    LEFT JOIN teams a ON a.id = m.team_a
    LEFT JOIN teams b ON b.id = m.team_b
    ORDER BY m.round, m.slot;
$$;

REVOKE ALL ON FUNCTION get_settings(), set_setting(text, text), _require_ready_match(bigint),
    match_schedule(bigint, timestamptz), match_lobby(bigint, text, text, timestamptz),
    match_resend(bigint, text), notify_queue(), notify_mark(bigint, text, text, text), bracket_full(),
    match_win(bigint, bigint, boolean), _require_open_match(bigint, timestamptz),
    _notify_fp(matches, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION get_settings(), set_setting(text, text),
    match_schedule(bigint, timestamptz), match_lobby(bigint, text, text, timestamptz),
    match_resend(bigint, text), notify_queue(), notify_mark(bigint, text, text, text), bracket_full(),
    match_win(bigint, bigint, boolean) TO exotic_app;

-- =====================================================================
-- Замена игроков в составе (аккаунт продан или потерян). Только из админки.
-- Можно и после закрепления сетки. EC004 неверный состав, EC005 нет команды.
-- =====================================================================
CREATE OR REPLACE FUNCTION update_team_roster(p_id bigint, p_players jsonb)
RETURNS TABLE (team_name text, tg_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    IF jsonb_typeof(p_players) IS DISTINCT FROM 'object' OR jsonb_typeof(p_players->'main') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'Неверный формат состава' USING ERRCODE = 'EC004';
    END IF;
    RETURN QUERY UPDATE teams t SET players = p_players WHERE t.id = p_id RETURNING t.team_name, t.tg_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Команда не найдена' USING ERRCODE = 'EC005';
    END IF;
END $$;
REVOKE ALL ON FUNCTION update_team_roster(bigint, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION update_team_roster(bigint, jsonb) TO exotic_app;

-- =====================================================================
-- Чек-ин, запросы замены от капитанов, завершение турнира.
-- EC005 нет команды, EC006 чек-ин закрыт.
-- =====================================================================
INSERT INTO settings (key, value) VALUES ('checkin_open', '0') ON CONFLICT (key) DO NOTHING;

CREATE OR REPLACE FUNCTION checkin_start() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    UPDATE teams SET checked_in_at = NULL WHERE checked_in_at IS NOT NULL;
    UPDATE settings SET value = '1' WHERE key = 'checkin_open';
END $$;

CREATE OR REPLACE FUNCTION checkin_stop() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE settings SET value = '0' WHERE key = 'checkin_open';
$$;

-- Отметка капитана: повторная не сбрасывает время первой.
CREATE OR REPLACE FUNCTION team_checkin(p_tg bigint) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v_name text;
BEGIN
    IF COALESCE((SELECT value FROM settings WHERE key = 'checkin_open'), '0') <> '1' THEN
        RAISE EXCEPTION 'Чек-ин сейчас закрыт' USING ERRCODE = 'EC006';
    END IF;
    UPDATE teams SET checked_in_at = COALESCE(checked_in_at, now()) WHERE tg_id = p_tg RETURNING team_name INTO v_name;
    IF v_name IS NULL THEN
        RAISE EXCEPTION 'Команда не найдена' USING ERRCODE = 'EC005';
    END IF;
    RETURN v_name;
END $$;

CREATE TABLE IF NOT EXISTS roster_requests (
    team_id    bigint PRIMARY KEY REFERENCES teams(id) ON DELETE CASCADE,
    players    jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
-- Запрос — текст капитана (кого, на кого, причина); состав меняет админ.
ALTER TABLE roster_requests ADD COLUMN IF NOT EXISTS note text;
ALTER TABLE roster_requests ALTER COLUMN players DROP NOT NULL;
REVOKE ALL ON roster_requests FROM PUBLIC;

DROP FUNCTION IF EXISTS roster_request_put(bigint, jsonb);
DROP FUNCTION IF EXISTS roster_request_mine(bigint);
DROP FUNCTION IF EXISTS roster_request_list();
DROP FUNCTION IF EXISTS roster_request_approve(bigint);
DROP FUNCTION IF EXISTS roster_request_reject(bigint);

CREATE OR REPLACE FUNCTION roster_request_put(p_tg bigint, p_note text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v_id bigint; v_name text;
BEGIN
    IF char_length(btrim(COALESCE(p_note, ''))) NOT BETWEEN 5 AND 800 THEN
        RAISE EXCEPTION 'Опишите замену' USING ERRCODE = 'EC004';
    END IF;
    SELECT id, team_name INTO v_id, v_name FROM teams WHERE tg_id = p_tg;
    IF v_id IS NULL THEN
        RAISE EXCEPTION 'Команда не найдена' USING ERRCODE = 'EC005';
    END IF;
    INSERT INTO roster_requests (team_id, note) VALUES (v_id, btrim(p_note))
    ON CONFLICT (team_id) DO UPDATE SET note = EXCLUDED.note, players = NULL, created_at = now();
    RETURN v_name;
END $$;

CREATE FUNCTION roster_request_mine(p_tg bigint) RETURNS TABLE (note text, created text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT COALESCE(r.note, ''), to_char(r.created_at AT TIME ZONE 'Asia/Tashkent', 'DD.MM HH24:MI')
    FROM roster_requests r JOIN teams t ON t.id = r.team_id WHERE t.tg_id = p_tg;
$$;

CREATE FUNCTION roster_request_list() RETURNS TABLE (team_id bigint, team_name text, note text, created text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT t.id, t.team_name, COALESCE(r.note, ''),
           to_char(r.created_at AT TIME ZONE 'Asia/Tashkent', 'DD.MM HH24:MI')
    FROM roster_requests r JOIN teams t ON t.id = r.team_id ORDER BY r.created_at;
$$;

-- Закрыть запрос (выполнен или отклонён): вернёт команду, чтобы написать капитану.
CREATE OR REPLACE FUNCTION roster_request_close(p_team bigint) RETURNS TABLE (team_name text, tg_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM roster_requests r WHERE r.team_id = p_team) THEN
        RAISE EXCEPTION 'Запрос не найден' USING ERRCODE = 'EC005';
    END IF;
    DELETE FROM roster_requests r WHERE r.team_id = p_team;
    RETURN QUERY SELECT t.team_name, t.tg_id FROM teams t WHERE t.id = p_team;
END $$;

-- Новый турнир с чистого листа: команды, сетка и запросы удаляются; админы, каналы и лимит остаются.
-- Архив прошлых турниров: пьедестал и снимок команд и матчей (JSON собирает приложение).
CREATE TABLE IF NOT EXISTS tournament_archive (
    id          bigserial PRIMARY KEY,
    finished_at timestamptz NOT NULL DEFAULT now(),
    title       text NOT NULL,
    champion    text,
    second      text,
    third       text,
    teams_count int NOT NULL DEFAULT 0,
    data        jsonb NOT NULL
);
REVOKE ALL ON tournament_archive FROM PUBLIC;
REVOKE ALL ON SEQUENCE tournament_archive_id_seq FROM PUBLIC;

DROP FUNCTION IF EXISTS tournament_reset(bigint);
CREATE OR REPLACE FUNCTION tournament_reset(p_actor bigint, p_archive jsonb DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM _require_senior(p_actor);
    PERFORM pg_advisory_xact_lock(4242);
    IF p_archive IS NOT NULL THEN
        INSERT INTO tournament_archive (title, champion, second, third, teams_count, data)
        VALUES (left(COALESCE(NULLIF(btrim(p_archive->>'title'), ''), 'EXOTIC CUP'), 80),
                left(p_archive->>'champion', 40), left(p_archive->>'second', 40), left(p_archive->>'third', 40),
                COALESCE(jsonb_array_length(p_archive->'teams'), 0), p_archive);
    END IF;
    UPDATE settings SET value = '' WHERE key = 'podium_ref';
    DELETE FROM matches;
    DELETE FROM roster_requests;
    IF to_regclass('waitlist') IS NOT NULL THEN
        EXECUTE 'DELETE FROM waitlist';
    END IF;
    DELETE FROM teams;
    PERFORM setval('teams_id_seq', 1, false);
    UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
    UPDATE settings SET value = '1' WHERE key = 'registration_open';
    UPDATE settings SET value = '0' WHERE key = 'checkin_open';
END $$;

REVOKE ALL ON FUNCTION checkin_start(), checkin_stop(), team_checkin(bigint),
    roster_request_put(bigint, text), roster_request_mine(bigint), roster_request_list(),
    roster_request_close(bigint), tournament_reset(bigint, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION checkin_start(), checkin_stop(), team_checkin(bigint),
    roster_request_put(bigint, text), roster_request_mine(bigint), roster_request_list(),
    roster_request_close(bigint), tournament_reset(bigint, jsonb) TO exotic_app;

-- =====================================================================
-- Судья, заметки к командам, лист ожидания, напоминания админам о матчах.
-- EC007 уже в листе ожидания, EC008 сетка уже собрана.
-- =====================================================================
CREATE OR REPLACE FUNCTION admin_set_judge(p_actor bigint, p_id bigint, p_judge boolean) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM _require_owner(p_actor);
    IF NOT EXISTS (SELECT 1 FROM admins WHERE id = p_id) THEN
        RAISE EXCEPTION 'Администратор не найден' USING ERRCODE = 'EC023';
    END IF;
    IF EXISTS (SELECT 1 FROM admins WHERE id = p_id AND is_owner) THEN
        RAISE EXCEPTION 'Главный администратор не может быть судьёй' USING ERRCODE = 'EC021';
    END IF;
    UPDATE admins SET is_judge = COALESCE(p_judge, false) WHERE id = p_id;
END $$;

ALTER TABLE teams ADD COLUMN IF NOT EXISTS admin_note text CHECK (char_length(admin_note) <= 500);

CREATE OR REPLACE FUNCTION team_notes() RETURNS TABLE (team_id bigint, note text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT t.id, t.admin_note FROM teams t WHERE t.admin_note IS NOT NULL;
$$;

CREATE OR REPLACE FUNCTION set_team_note(p_id bigint, p_note text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    UPDATE teams SET admin_note = NULLIF(left(btrim(COALESCE(p_note, '')), 500), '') WHERE id = p_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Команда не найдена' USING ERRCODE = 'EC005';
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS waitlist (
    id          bigserial PRIMARY KEY,
    created_at  timestamptz NOT NULL DEFAULT now(),
    team_name   text   NOT NULL CHECK (char_length(team_name) BETWEEN 2 AND 40),
    captain     text   NOT NULL CHECK (char_length(captain) BETWEEN 2 AND 60),
    contact     text   NOT NULL CHECK (char_length(contact) BETWEEN 3 AND 60),
    players     jsonb  NOT NULL,
    tg_id       bigint NOT NULL UNIQUE,
    tg_username text
);
CREATE UNIQUE INDEX IF NOT EXISTS waitlist_name_uniq ON waitlist (lower(btrim(team_name)));
ALTER TABLE waitlist ADD COLUMN IF NOT EXISTS lang text NOT NULL DEFAULT 'ru' CHECK (lang IN ('ru', 'uz'));
REVOKE ALL ON waitlist FROM PUBLIC;
REVOKE ALL ON SEQUENCE waitlist_id_seq FROM PUBLIC;

CREATE OR REPLACE FUNCTION waitlist_count() RETURNS int
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT count(*)::int FROM waitlist;
$$;

CREATE OR REPLACE FUNCTION waitlist_join(p_team text, p_captain text, p_contact text, p_players jsonb,
                                         p_tg_id bigint, p_tg_username text) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v_name text := btrim(p_team);
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    IF COALESCE((SELECT value FROM settings WHERE key = 'registration_open'), '1') <> '1'
       OR _bracket_state() <> 'none' THEN
        RAISE EXCEPTION 'Регистрация закрыта' USING ERRCODE = 'EC035';
    END IF;
    IF EXISTS (SELECT 1 FROM teams t WHERE t.tg_id = p_tg_id) THEN
        RAISE EXCEPTION 'Вы уже зарегистрировали команду' USING ERRCODE = 'EC003';
    END IF;
    IF EXISTS (SELECT 1 FROM waitlist w WHERE w.tg_id = p_tg_id) THEN
        RAISE EXCEPTION 'Вы уже в листе ожидания' USING ERRCODE = 'EC007';
    END IF;
    IF EXISTS (SELECT 1 FROM teams t WHERE lower(btrim(t.team_name)) = lower(v_name))
       OR EXISTS (SELECT 1 FROM waitlist w WHERE lower(btrim(w.team_name)) = lower(v_name)) THEN
        RAISE EXCEPTION 'Команда с таким названием уже есть' USING ERRCODE = 'EC002';
    END IF;
    IF (SELECT count(*) FROM waitlist) >= 100 THEN
        RAISE EXCEPTION 'Лист ожидания заполнен' USING ERRCODE = 'EC001';
    END IF;
    INSERT INTO waitlist (team_name, captain, contact, players, tg_id, tg_username)
    VALUES (v_name, btrim(p_captain), btrim(p_contact), p_players, p_tg_id, NULLIF(p_tg_username, ''));
    RETURN (SELECT count(*)::int FROM waitlist);
END $$;

CREATE OR REPLACE FUNCTION waitlist_list()
RETURNS TABLE (id bigint, pos int, created text, team_name text, captain text, contact text,
               players jsonb, tg_id bigint, tg_username text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT w.id, (row_number() OVER (ORDER BY w.id))::int,
           to_char(w.created_at AT TIME ZONE 'Asia/Tashkent', 'DD.MM.YYYY HH24:MI'),
           w.team_name, w.captain, w.contact, w.players, w.tg_id, w.tg_username
    FROM waitlist w ORDER BY w.id;
$$;

CREATE OR REPLACE FUNCTION waitlist_mine(p_tg bigint) RETURNS TABLE (pos int, team_name text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT l.pos, l.team_name FROM waitlist_list() l WHERE l.tg_id = p_tg;
$$;

-- Из резерва в турнир: только пока сетка не собрана и есть свободное место.
CREATE OR REPLACE FUNCTION waitlist_promote(p_id bigint) RETURNS TABLE (tg_id bigint, team_name text, place int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE w waitlist;
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    SELECT * INTO w FROM waitlist WHERE id = p_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Команды нет в листе ожидания' USING ERRCODE = 'EC005';
    END IF;
    IF _bracket_state() <> 'none' THEN
        RAISE EXCEPTION 'Сетка уже собрана: добавить команду нельзя' USING ERRCODE = 'EC008';
    END IF;
    IF (SELECT count(*) FROM teams) >= (SELECT value::int FROM settings WHERE key = 'max_teams') THEN
        RAISE EXCEPTION 'Мест нет: удалите команду или увеличьте лимит' USING ERRCODE = 'EC001';
    END IF;
    DELETE FROM waitlist WHERE id = p_id;
    INSERT INTO teams (team_name, captain, contact, players, tg_id, tg_username, lang)
    VALUES (w.team_name, w.captain, w.contact, w.players, w.tg_id, w.tg_username, w.lang);
    RETURN QUERY SELECT w.tg_id, w.team_name, (SELECT count(*)::int FROM teams);
END $$;

CREATE OR REPLACE FUNCTION waitlist_remove(p_id bigint) RETURNS TABLE (tg_id bigint, team_name text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    RETURN QUERY DELETE FROM waitlist w WHERE w.id = p_id RETURNING w.tg_id, w.team_name;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Команды нет в листе ожидания' USING ERRCODE = 'EC005';
    END IF;
END $$;

-- Напоминания админам: отпечаток = время начала, перенос матча снова включает напоминание.
ALTER TABLE matches ADD COLUMN IF NOT EXISTS alert_late text;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS alert_lobby text;

DROP FUNCTION IF EXISTS admin_alert_queue();
CREATE FUNCTION admin_alert_queue()
RETURNS TABLE (match_id bigint, match_no int, round int, total_rounds int, team_a_name text, team_b_name text,
               starts_at timestamptz, lobby_code text, alert_late text, alert_lobby text, fp text, is_third boolean,
               team_a bigint, team_b bigint, alert_tp text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH numbered AS (
        SELECT m, (row_number() OVER (ORDER BY m.round, m.slot))::int AS no,
               (SELECT max(x.round) FROM matches x)::int AS total
        FROM matches m
    )
    SELECT (n.m).id, n.no, (n.m).round, n.total, a.team_name, b.team_name, (n.m).starts_at, (n.m).lobby_code,
           (n.m).alert_late, (n.m).alert_lobby, (n.m).starts_at::text, ((n.m).round = n.total AND (n.m).slot = 1),
           (n.m).team_a, (n.m).team_b, (n.m).alert_tp
    FROM numbered n
    JOIN teams a ON a.id = (n.m).team_a
    JOIN teams b ON b.id = (n.m).team_b
    WHERE _bracket_state() = 'locked' AND (n.m).starts_at IS NOT NULL AND (n.m).winner IS NULL
    ORDER BY (n.m).starts_at;
$$;

CREATE OR REPLACE FUNCTION admin_alert_mark(p_match bigint, p_kind text, p_fp text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF p_kind = 'late' THEN
        UPDATE matches SET alert_late = p_fp WHERE id = p_match;
    ELSIF p_kind = 'lobby' THEN
        UPDATE matches SET alert_lobby = p_fp WHERE id = p_match;
    ELSIF p_kind = 'tp' THEN
        UPDATE matches SET alert_tp = p_fp WHERE id = p_match;
    ELSE
        RAISE EXCEPTION 'Неизвестное напоминание' USING ERRCODE = 'EC040';
    END IF;
END $$;

REVOKE ALL ON FUNCTION admin_set_judge(bigint, bigint, boolean), team_notes(), set_team_note(bigint, text),
    waitlist_count(), waitlist_join(text, text, text, jsonb, bigint, text), waitlist_list(), waitlist_mine(bigint),
    waitlist_promote(bigint), waitlist_remove(bigint), admin_alert_queue(), admin_alert_mark(bigint, text, text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION admin_set_judge(bigint, bigint, boolean), team_notes(), set_team_note(bigint, text),
    waitlist_count(), waitlist_join(text, text, text, jsonb, bigint, text), waitlist_list(), waitlist_mine(bigint),
    waitlist_promote(bigint), waitlist_remove(bigint), admin_alert_queue(), admin_alert_mark(bigint, text, text)
    TO exotic_app;

-- Роль админа: admin — обычный, judge — судья, senior — старший. Назначает только главный.
CREATE OR REPLACE FUNCTION admin_set_role(p_actor bigint, p_id bigint, p_role text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM _require_owner(p_actor);
    IF p_role NOT IN ('admin', 'judge', 'senior') THEN
        RAISE EXCEPTION 'Неизвестная роль' USING ERRCODE = 'EC040';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM admins WHERE id = p_id) THEN
        RAISE EXCEPTION 'Администратор не найден' USING ERRCODE = 'EC023';
    END IF;
    IF EXISTS (SELECT 1 FROM admins WHERE id = p_id AND is_owner) THEN
        RAISE EXCEPTION 'Роль главного администратора не меняется' USING ERRCODE = 'EC021';
    END IF;
    UPDATE admins SET is_judge = (p_role = 'judge'), is_senior = (p_role = 'senior') WHERE id = p_id;
END $$;
REVOKE ALL ON FUNCTION admin_set_role(bigint, bigint, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION admin_set_role(bigint, bigint, text) TO exotic_app;

-- =====================================================================
-- Счёт матча и пост с результатом в канале. EC038 неверный счёт.
-- =====================================================================
CREATE OR REPLACE FUNCTION match_score(p_match bigint, p_a int, p_b int) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE m matches;
BEGIN
    SELECT * INTO m FROM matches WHERE id = p_match;
    IF NOT FOUND OR m.winner IS NULL THEN
        RAISE EXCEPTION 'Сначала отметьте победителя' USING ERRCODE = 'EC033';
    END IF;
    IF p_a NOT BETWEEN 0 AND 9 OR p_b NOT BETWEEN 0 AND 9
       OR (m.winner = m.team_a AND p_a <= p_b) OR (m.winner = m.team_b AND p_b <= p_a) THEN
        RAISE EXCEPTION 'Счёт должен быть от 0 до 9, и у победителя больше' USING ERRCODE = 'EC038';
    END IF;
    UPDATE matches SET score_a = p_a, score_b = p_b WHERE id = p_match;
END $$;

CREATE OR REPLACE FUNCTION match_post_set(p_match bigint, p_ref text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE matches SET post_ref = NULLIF(left(p_ref, 120), '') WHERE id = p_match;
$$;

REVOKE ALL ON FUNCTION match_score(bigint, int, int), match_post_set(bigint, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION match_score(bigint, int, int), match_post_set(bigint, text) TO exotic_app;

-- =====================================================================
-- Статистика канала: число подписчиков по дням (Bot API не отдаёт просмотры).
-- =====================================================================
CREATE TABLE IF NOT EXISTS channel_stats (
    day     date NOT NULL,
    channel text NOT NULL,
    members int  NOT NULL CHECK (members >= 0),
    PRIMARY KEY (channel, day)
);
REVOKE ALL ON channel_stats FROM PUBLIC;

CREATE OR REPLACE FUNCTION channel_stats_put(p_channel text, p_members int) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    INSERT INTO channel_stats (day, channel, members)
    VALUES ((now() AT TIME ZONE 'Asia/Tashkent')::date, left(p_channel, 64), GREATEST(p_members, 0))
    ON CONFLICT (channel, day) DO UPDATE SET members = EXCLUDED.members;
$$;

CREATE OR REPLACE FUNCTION channel_stats_list(p_channel text, p_days int)
RETURNS TABLE (day date, members int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT s.day, s.members FROM channel_stats s
    WHERE s.channel = p_channel
      AND s.day > (now() AT TIME ZONE 'Asia/Tashkent')::date - LEAST(GREATEST(p_days, 1), 365)
    ORDER BY s.day;
$$;

REVOKE ALL ON FUNCTION channel_stats_put(text, int), channel_stats_list(text, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION channel_stats_put(text, int), channel_stats_list(text, int) TO exotic_app;

-- =====================================================================
-- Язык капитана, тексты (правила, призы), архив турниров.
-- =====================================================================
CREATE OR REPLACE FUNCTION team_set_lang(p_tg bigint, p_lang text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF p_lang NOT IN ('ru', 'uz') THEN
        RETURN;
    END IF;
    UPDATE teams SET lang = p_lang WHERE tg_id = p_tg;
    UPDATE waitlist SET lang = p_lang WHERE tg_id = p_tg;
END $$;

CREATE OR REPLACE FUNCTION get_texts()
RETURNS TABLE (rules_ru text, rules_uz text, prize_1 text, prize_2 text, prize_3 text, podium_ref text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT COALESCE((SELECT value FROM settings WHERE key = 'rules_ru'), ''),
           COALESCE((SELECT value FROM settings WHERE key = 'rules_uz'), ''),
           COALESCE((SELECT value FROM settings WHERE key = 'prize_1'), ''),
           COALESCE((SELECT value FROM settings WHERE key = 'prize_2'), ''),
           COALESCE((SELECT value FROM settings WHERE key = 'prize_3'), ''),
           COALESCE((SELECT value FROM settings WHERE key = 'podium_ref'), '');
$$;

CREATE OR REPLACE FUNCTION archive_list()
RETURNS TABLE (id bigint, finished text, title text, champion text, second text, third text, teams_count int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT a.id, to_char(a.finished_at AT TIME ZONE 'Asia/Tashkent', 'DD.MM.YYYY HH24:MI'), a.title,
           a.champion, a.second, a.third, a.teams_count
    FROM tournament_archive a ORDER BY a.finished_at DESC LIMIT 200;
$$;

CREATE OR REPLACE FUNCTION archive_get(p_id bigint) RETURNS TABLE (id bigint, finished text, title text, data jsonb)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT a.id, to_char(a.finished_at AT TIME ZONE 'Asia/Tashkent', 'DD.MM.YYYY HH24:MI'), a.title, a.data
    FROM tournament_archive a WHERE a.id = p_id;
$$;

-- Язык капитана: из заявки команды, иначе из листа ожидания, иначе русский
CREATE OR REPLACE FUNCTION lang_of(p_tg bigint) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT COALESCE((SELECT t.lang FROM teams t WHERE t.tg_id = p_tg LIMIT 1),
                    (SELECT w.lang FROM waitlist w WHERE w.tg_id = p_tg ORDER BY w.id LIMIT 1), 'ru');
$$;

REVOKE ALL ON FUNCTION team_set_lang(bigint, text), get_texts(), archive_list(), archive_get(bigint), lang_of(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION team_set_lang(bigint, text), get_texts(), archive_list(), archive_get(bigint), lang_of(bigint) TO exotic_app;

-- ---------- Заявки капитанов: результат матча и апелляции ----------
CREATE TABLE IF NOT EXISTS captain_reports (
    id         bigserial PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    team_id    bigint NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    match_id   bigint REFERENCES matches(id) ON DELETE SET NULL,
    kind       text NOT NULL CHECK (kind IN ('result', 'appeal')),
    score_my   int,
    score_op   int,
    note       text NOT NULL DEFAULT '' CHECK (char_length(note) <= 1000),
    files      int NOT NULL DEFAULT 0,
    status     text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'rejected')),
    closed_at  timestamptz
);
REVOKE ALL ON captain_reports FROM PUBLIC;
REVOKE ALL ON SEQUENCE captain_reports_id_seq FROM PUBLIC;

CREATE OR REPLACE FUNCTION report_put(p_tg bigint, p_kind text, p_match bigint, p_my int, p_op int,
                                      p_note text, p_files int)
RETURNS TABLE (id bigint, team_name text, replaced boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE t teams; m matches; v_note text := btrim(COALESCE(p_note, '')); v_id bigint;
BEGIN
    PERFORM pg_advisory_xact_lock(4242);
    SELECT * INTO t FROM teams WHERE tg_id = p_tg;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Отправлять может только капитан зарегистрированной команды' USING ERRCODE = 'EC005';
    END IF;
    IF p_kind NOT IN ('result', 'appeal') THEN
        RAISE EXCEPTION 'Неизвестный тип заявки' USING ERRCODE = 'EC004';
    END IF;
    SELECT * INTO m FROM matches WHERE matches.id = p_match;
    IF NOT FOUND OR t.id NOT IN (COALESCE(m.team_a, 0), COALESCE(m.team_b, 0)) THEN
        RAISE EXCEPTION 'Это не ваш матч' USING ERRCODE = 'EC042';
    END IF;
    IF p_kind = 'result' THEN
        IF m.winner IS NOT NULL OR m.team_a IS NULL OR m.team_b IS NULL THEN
            RAISE EXCEPTION 'Результат этого матча уже отмечен или соперник ещё не известен' USING ERRCODE = 'EC044';
        END IF;
        IF p_my IS NULL OR p_op IS NULL OR p_my NOT BETWEEN 0 AND 4 OR p_op NOT BETWEEN 0 AND 4 OR p_my = p_op THEN
            RAISE EXCEPTION 'Счёт от 0 до 4, ничьей быть не может' USING ERRCODE = 'EC038';
        END IF;
        IF char_length(v_note) > 300 THEN
            RAISE EXCEPTION 'Комментарий — до 300 символов' USING ERRCODE = 'EC004';
        END IF;
        UPDATE captain_reports r SET score_my = p_my, score_op = p_op, note = v_note,
               files = GREATEST(p_files, 0), created_at = now()
        WHERE r.team_id = t.id AND r.match_id = p_match AND r.kind = 'result' AND r.status = 'open'
        RETURNING r.id INTO v_id;
        IF v_id IS NOT NULL THEN
            RETURN QUERY SELECT v_id, t.team_name, true;
            RETURN;
        END IF;
    ELSE
        IF char_length(v_note) NOT BETWEEN 10 AND 1000 THEN
            RAISE EXCEPTION 'Опишите проблему: от 10 до 1000 символов' USING ERRCODE = 'EC004';
        END IF;
        IF (SELECT count(*) FROM captain_reports r WHERE r.team_id = t.id AND r.kind = 'appeal' AND r.status = 'open') >= 3 THEN
            RAISE EXCEPTION 'У команды уже 3 открытые апелляции — дождитесь решения' USING ERRCODE = 'EC043';
        END IF;
        p_my := NULL; p_op := NULL;
    END IF;
    INSERT INTO captain_reports (team_id, match_id, kind, score_my, score_op, note, files)
    VALUES (t.id, p_match, p_kind, p_my, p_op, v_note, GREATEST(p_files, 0)) RETURNING captain_reports.id INTO v_id;
    RETURN QUERY SELECT v_id, t.team_name, false;
END $$;

CREATE OR REPLACE FUNCTION report_list()
RETURNS TABLE (id bigint, created text, kind text, team_id bigint, team_name text, match_id bigint,
               score_my int, score_op int, note text, files int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT r.id, to_char(r.created_at AT TIME ZONE 'Asia/Tashkent', 'DD.MM HH24:MI'), r.kind, r.team_id, t.team_name,
           r.match_id, r.score_my, r.score_op, r.note, r.files
    FROM captain_reports r JOIN teams t ON t.id = r.team_id
    WHERE r.status = 'open' ORDER BY r.id;
$$;

CREATE OR REPLACE FUNCTION report_close(p_id bigint, p_status text)
RETURNS TABLE (tg_id bigint, team_name text, kind text, lang text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF p_status NOT IN ('done', 'rejected') THEN
        RAISE EXCEPTION 'Неизвестное решение' USING ERRCODE = 'EC004';
    END IF;
    RETURN QUERY
    UPDATE captain_reports r SET status = p_status, closed_at = now()
    FROM teams t WHERE r.id = p_id AND r.status = 'open' AND t.id = r.team_id
    RETURNING t.tg_id, t.team_name, r.kind, t.lang;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Заявка уже рассмотрена' USING ERRCODE = 'EC005';
    END IF;
END $$;

REVOKE ALL ON FUNCTION report_put(bigint, text, bigint, int, int, text, int), report_list(), report_close(bigint, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION report_put(bigint, text, bigint, int, int, text, int), report_list(), report_close(bigint, text) TO exotic_app;

-- Файл регламента: Telegram file_id|имя файла|дата загрузки (сам файл хранится в Telegram)
CREATE OR REPLACE FUNCTION get_rules_file() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT COALESCE((SELECT value FROM settings WHERE key = 'rules_file'), '');
$$;
REVOKE ALL ON FUNCTION get_rules_file() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION get_rules_file() TO exotic_app;

-- ---------- Решения из Telegram: админ с подтверждённым Telegram (включённая 2FA) ----------
CREATE OR REPLACE FUNCTION admin_by_tg(p_tg bigint)
RETURNS TABLE (id bigint, login text, is_owner boolean, is_judge boolean, is_senior boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT a.id, a.login, a.is_owner, a.is_judge, a.is_senior
    FROM admins a WHERE a.tg_chat_id = p_tg AND a.twofa AND a.active LIMIT 1;
$$;
REVOKE ALL ON FUNCTION admin_by_tg(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION admin_by_tg(bigint) TO exotic_app;

-- ---------- Отложенные посты в канал ----------
CREATE TABLE IF NOT EXISTS scheduled_posts (
    id         bigserial PRIMARY KEY,
    post_at    timestamptz NOT NULL,
    body       text NOT NULL DEFAULT '' CHECK (char_length(body) <= 3500),
    file_id    text,
    file_photo boolean NOT NULL DEFAULT false,
    file_name  text,
    author     text NOT NULL,
    status     text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sending', 'sent', 'failed', 'cancelled')),
    created_at timestamptz NOT NULL DEFAULT now()
);
REVOKE ALL ON scheduled_posts FROM PUBLIC;
REVOKE ALL ON SEQUENCE scheduled_posts_id_seq FROM PUBLIC;

CREATE OR REPLACE FUNCTION sched_add(p_at timestamptz, p_body text, p_file_id text, p_photo boolean,
                                     p_name text, p_author text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE v_id bigint;
BEGIN
    IF p_at < now() + interval '1 minute' OR p_at > now() + interval '30 days' THEN
        RAISE EXCEPTION 'Время публикации — от 1 минуты до 30 дней вперёд' USING ERRCODE = 'EC045';
    END IF;
    IF btrim(COALESCE(p_body, '')) = '' AND p_file_id IS NULL THEN
        RAISE EXCEPTION 'Нужен текст или файл' USING ERRCODE = 'EC004';
    END IF;
    IF (SELECT count(*) FROM scheduled_posts WHERE status = 'pending') >= 50 THEN
        RAISE EXCEPTION 'Уже 50 запланированных постов' USING ERRCODE = 'EC045';
    END IF;
    INSERT INTO scheduled_posts (post_at, body, file_id, file_photo, file_name, author)
    VALUES (p_at, btrim(COALESCE(p_body, '')), p_file_id, COALESCE(p_photo, false), left(p_name, 120), left(p_author, 40))
    RETURNING id INTO v_id;
    RETURN v_id;
END $$;

CREATE OR REPLACE FUNCTION sched_list()
RETURNS TABLE (id bigint, post_at timestamptz, body text, file_name text, author text, status text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT s.id, s.post_at, s.body, s.file_name, s.author, s.status FROM scheduled_posts s
    WHERE s.status IN ('pending', 'sending') OR s.post_at > now() - interval '2 days'
    ORDER BY s.post_at DESC LIMIT 60;
$$;

CREATE OR REPLACE FUNCTION sched_cancel(p_id bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    UPDATE scheduled_posts SET status = 'cancelled' WHERE id = p_id AND status = 'pending';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Пост уже опубликован или отменён' USING ERRCODE = 'EC005';
    END IF;
END $$;

-- Забрать наступившие посты: помечаем 'sending' сразу, чтобы второй процесс не отправил их ещё раз.
CREATE OR REPLACE FUNCTION sched_take_due()
RETURNS TABLE (id bigint, body text, file_id text, file_photo boolean, file_name text, author text)
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE scheduled_posts s SET status = 'sending'
    WHERE s.id IN (SELECT x.id FROM scheduled_posts x WHERE x.status = 'pending' AND x.post_at <= now()
                   ORDER BY x.post_at LIMIT 10 FOR UPDATE SKIP LOCKED)
    RETURNING s.id, s.body, s.file_id, s.file_photo, s.file_name, s.author;
$$;

CREATE OR REPLACE FUNCTION sched_done(p_id bigint, p_ok boolean) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE scheduled_posts SET status = CASE WHEN p_ok THEN 'sent' ELSE 'failed' END WHERE id = p_id AND status = 'sending';
$$;

CREATE OR REPLACE FUNCTION sched_next() RETURNS timestamptz
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT min(post_at) FROM scheduled_posts WHERE status = 'pending';
$$;

REVOKE ALL ON FUNCTION sched_add(timestamptz, text, text, boolean, text, text), sched_list(), sched_cancel(bigint),
    sched_take_due(), sched_done(bigint, boolean), sched_next() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sched_add(timestamptz, text, text, boolean, text, text), sched_list(), sched_cancel(bigint),
    sched_take_due(), sched_done(bigint, boolean), sched_next() TO exotic_app;

-- Группа капитанов в Telegram: chat_id|название (бот только проверяет, кто в ней состоит, и ничего туда не пишет)
CREATE OR REPLACE FUNCTION get_captain_group() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT COALESCE((SELECT value FROM settings WHERE key = 'captain_group'), '');
$$;
REVOKE ALL ON FUNCTION get_captain_group() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION get_captain_group() TO exotic_app;

-- Ручная отметка админа «капитан в группе / нет» (важнее автоматической проверки)
ALTER TABLE teams ADD COLUMN IF NOT EXISTS group_mark text CHECK (group_mark IN ('in', 'out'));

CREATE OR REPLACE FUNCTION team_group_mark(p_team bigint, p_mark text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF p_mark IS NOT NULL AND p_mark NOT IN ('in', 'out') THEN
        RAISE EXCEPTION 'Отметка: в группе или нет' USING ERRCODE = 'EC004';
    END IF;
    UPDATE teams SET group_mark = p_mark WHERE id = p_team;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Команда не найдена' USING ERRCODE = 'EC005';
    END IF;
END $$;

CREATE OR REPLACE FUNCTION group_marks() RETURNS TABLE (team_id bigint, mark text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT t.id, t.group_mark FROM teams t WHERE t.group_mark IS NOT NULL;
$$;
REVOKE ALL ON FUNCTION team_group_mark(bigint, text), group_marks() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION team_group_mark(bigint, text), group_marks() TO exotic_app;
