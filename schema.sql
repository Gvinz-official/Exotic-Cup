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
    SELECT value::int INTO v_max FROM settings WHERE key = 'max_teams';
    SELECT count(*) INTO v_total FROM teams;
    IF v_total >= v_max THEN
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

-- Список с номером места и датой по Ташкенту.
CREATE OR REPLACE FUNCTION list_teams()
RETURNS TABLE (id bigint, place int, created text, team_name text, captain text,
               contact text, players jsonb, tg_id bigint, tg_username text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT t.id, (row_number() OVER (ORDER BY t.id))::int,
           to_char(t.created_at AT TIME ZONE 'Asia/Tashkent', 'DD.MM.YYYY HH24:MI'),
           t.team_name, t.captain, t.contact, t.players, t.tg_id, t.tg_username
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
