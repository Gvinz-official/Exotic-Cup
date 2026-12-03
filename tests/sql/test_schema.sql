-- Тесты схемы Exotic Cup. Каждый блок падает с ASSERT, если поведение неверное.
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

-- 1. первая регистрация -> место 1, лимит по умолчанию 32
DO $$
DECLARE r record;
BEGIN
  SELECT * INTO r FROM register_team('Alpha', 'Cap', '@cap', '{"main":[],"subs":[]}', 1, 'cap');
  ASSERT r.place = 1, 'place should be 1';
  ASSERT r.total = 1, 'total should be 1';
  ASSERT r.max_teams = 32, 'default limit 32';
END $$;

-- 2. то же название в другом регистре и с пробелами -> EC002
SELECT pg_temp.expect_err($q$SELECT register_team('  ALPHA ', 'Xx', '@xx', '{}', 2, 'x')$q$, 'EC002');

-- 3. тот же Telegram -> EC003
SELECT pg_temp.expect_err($q$SELECT register_team('Beta', 'Xx', '@xx', '{}', 1, 'cap')$q$, 'EC003');

-- 4. название сохраняется без пробелов по краям
DO $$ BEGIN
  PERFORM register_team('  Gamma  ', 'Gg', '@gg', '{}', 3, NULL);
  ASSERT (SELECT team_name FROM teams WHERE tg_id = 3) = 'Gamma', 'name trimmed';
END $$;

-- 5. лимит ниже текущего числа: никто не удалён, новые отклоняются
DO $$ BEGIN
  ASSERT set_max_teams(1) = 1, 'limit set';
  ASSERT (SELECT taken FROM tournament_status()) = 2, 'nobody deleted';
END $$;
SELECT pg_temp.expect_err($q$SELECT register_team('Delta', 'Dd', '@dd', '{}', 4, NULL)$q$, 'EC001');

-- 6. неверный лимит -> EC004
SELECT pg_temp.expect_err($q$SELECT set_max_teams(0)$q$, 'EC004');
SELECT pg_temp.expect_err($q$SELECT set_max_teams(1001)$q$, 'EC004');

-- 7. удаление возвращает tg_id, места пересчитываются
DO $$
DECLARE r record; deleted bigint;
BEGIN
  PERFORM set_max_teams(10);
  deleted := delete_team((SELECT id FROM teams WHERE tg_id = 1));
  ASSERT deleted = 1, 'delete returns tg_id';
  ASSERT delete_team(999999) IS NULL, 'missing id -> NULL';
  ASSERT (SELECT taken FROM tournament_status()) = 1, 'one left';
  SELECT * INTO r FROM register_team('Alpha', 'Cap', '@cap', '{}', 1, 'cap');
  ASSERT r.place = 2 AND r.total = 2, 'name and tg free again; place recounted';
END $$;

-- 8. роль приложения: может вызывать функции и читать, но не писать напрямую
SET ROLE exotic_app;
DO $$ BEGIN
  ASSERT (SELECT count(*) FROM teams) = 2, 'app can read';
  PERFORM register_team('Epsilon', 'Ee', '@ee', '{}', 5, NULL);
  PERFORM set_max_teams(12);
END $$;
SELECT pg_temp.expect_err($q$INSERT INTO teams(team_name, captain, contact, players, tg_id) VALUES ('Zz','Zz','@zz','{}',9)$q$, '42501');
SELECT pg_temp.expect_err($q$DELETE FROM teams$q$, '42501');
SELECT pg_temp.expect_err($q$UPDATE settings SET value = '999'$q$, '42501');
SELECT pg_temp.expect_err($q$DROP TABLE teams$q$, '42501');
RESET ROLE;

-- 9. функция списка с местами и датой по Ташкенту
DO $$
DECLARE r record;
BEGIN
  SELECT * INTO r FROM list_teams() ORDER BY place LIMIT 1;
  ASSERT r.place = 1, 'list starts at 1';
  ASSERT r.created ~ '^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}$', 'created formatted: ' || r.created;
END $$;
