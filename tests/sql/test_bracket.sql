-- Тесты закрытия регистрации и сетки на вылет. В конце база очищается для следующих тестов.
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

CREATE OR REPLACE FUNCTION pg_temp.add_teams(n int) RETURNS void AS $$
BEGIN
  FOR i IN 1..n LOOP
    PERFORM register_team('Team ' || i, 'Cap' || i, '@cap' || i, '{}', 1000 + i, NULL);
  END LOOP;
END $$ LANGUAGE plpgsql;

-- Сводка: регистрация открыта, сетки нет
DO $$
DECLARE r record;
BEGIN
  SELECT * INTO r FROM tournament_info();
  ASSERT r.registration_open AND r.bracket_state = 'none', 'defaults';
END $$;

-- 1. собирать при открытой регистрации нельзя; 1 команда — мало
SELECT pg_temp.add_teams(1);
SELECT pg_temp.expect_err($q$SELECT bracket_build()$q$, 'EC032');
SELECT set_registration(false);
SELECT pg_temp.expect_err($q$SELECT bracket_build()$q$, 'EC031');
SELECT pg_temp.expect_err($q$SELECT register_team('Late', 'Late', '@late', '{}', 9999, NULL)$q$, 'EC035');

-- 2. 3 команды → сетка на 4: 2 матча 1-го раунда (один с пропуском) + финал; прошедший по пропуску уже в финале
DO $$
DECLARE bye record; fin record;
BEGIN
  PERFORM set_registration(true);
  PERFORM register_team('Team 2', 'Cap2', '@cap2', '{}', 1002, NULL);
  PERFORM register_team('Team 3', 'Cap3', '@cap3', '{}', 1003, NULL);
  PERFORM set_registration(false);
  PERFORM bracket_build();
  ASSERT bracket_state() = 'draft', 'draft';
  ASSERT (SELECT count(*) FROM bracket_get() WHERE round = 1) = 2, 'round 1 = 2 matches';
  ASSERT (SELECT count(*) FROM bracket_get() WHERE round = 2) = 1, 'final';
  SELECT * INTO bye FROM bracket_get() WHERE round = 1 AND (team_a IS NULL OR team_b IS NULL);
  ASSERT bye.winner IS NOT NULL AND bye.winner = COALESCE(bye.team_a, bye.team_b), 'bye auto-wins';
  SELECT * INTO fin FROM bracket_get() WHERE round = 2;
  ASSERT bye.winner IN (fin.team_a, fin.team_b), 'bye winner placed in final';
  ASSERT (SELECT count(*) FROM bracket_get() WHERE team_a IS NULL AND team_b IS NULL AND round = 1) = 0, 'no empty match';
END $$;

-- 3. в черновике победителя отметить нельзя; перемешивание пересобирает
SELECT pg_temp.expect_err($q$SELECT match_win((SELECT id FROM bracket_get() WHERE round=1 AND team_a IS NOT NULL AND team_b IS NOT NULL), (SELECT team_a FROM bracket_get() WHERE round=1 AND team_a IS NOT NULL AND team_b IS NOT NULL))$q$, 'EC036');
SELECT bracket_build();

-- 4. удаление команды из черновика удаляет черновик
DO $$ BEGIN
  PERFORM delete_team((SELECT id FROM teams WHERE tg_id = 1003));
  ASSERT bracket_state() = 'none', 'draft dropped';
  ASSERT (SELECT count(*) FROM bracket_get()) = 0, 'no matches';
END $$;

-- 5. открытие регистрации при черновике удаляет черновик
DO $$ BEGIN
  PERFORM bracket_build();
  ASSERT set_registration(true) = 'none', 'reopen drops draft';
  ASSERT (SELECT count(*) FROM matches) = 0, 'matches gone';
END $$;

-- 5b. закрепить можно только тот черновик, который видел админ
DO $$
DECLARE t1 text;
BEGIN
  PERFORM register_team('Team 1', 'Cap1', '@cap1', '{}', 2001, NULL) WHERE false;
END $$;
SELECT set_registration(false);
SELECT bracket_build();
CREATE TEMP TABLE seen AS SELECT max(id)::text AS t FROM matches;
SELECT bracket_build();
SELECT pg_temp.expect_err($q$SELECT bracket_lock((SELECT t FROM seen))$q$, 'EC037');
SELECT pg_temp.expect_err($q$SELECT bracket_lock('garbage')$q$, 'EC037');
DO $$ BEGIN ASSERT bracket_state() = 'draft', 'still draft'; END $$;
SELECT set_registration(true);

-- 6. 8 команд: 4/2/1; закрепление; дальше ни перемешать, ни удалить, ни открыть
DO $$ BEGIN
  PERFORM register_team('Team ' || i, 'Cap' || i, '@cap' || i, '{}', 1000 + i, NULL) FROM generate_series(3, 8) i;
  PERFORM set_registration(false);
  PERFORM bracket_build();
  ASSERT (SELECT count(*) FROM bracket_get() WHERE round = 1) = 4, 'r1';
  ASSERT (SELECT count(*) FROM bracket_get() WHERE round = 2) = 2, 'r2';
  ASSERT (SELECT count(*) FROM bracket_get() WHERE round = 3 AND slot = 0) = 1, 'r3 final';
  ASSERT (SELECT count(*) FROM bracket_get() WHERE round = 3 AND slot = 1) = 1, 'r3 third place';
  ASSERT (SELECT count(DISTINCT x) FROM (SELECT team_a x FROM bracket_get() WHERE round = 1
                                          UNION ALL SELECT team_b FROM bracket_get() WHERE round = 1) t) = 8, 'all teams once';
  PERFORM bracket_lock((SELECT max(id)::text FROM matches));
  ASSERT bracket_state() = 'locked', 'locked';
END $$;
SELECT pg_temp.expect_err($q$SELECT bracket_build()$q$, 'EC030');
SELECT pg_temp.expect_err($q$SELECT bracket_lock((SELECT max(id)::text FROM matches))$q$, 'EC030');
SELECT pg_temp.expect_err($q$SELECT delete_team((SELECT min(id) FROM teams))$q$, 'EC030');
SELECT pg_temp.expect_err($q$SELECT set_registration(true)$q$, 'EC030');

-- 7. победитель уходит в нужный слот; матч без соперника → EC033; чужая команда → EC033
DO $$
DECLARE m0 record; m1 record; nxt record;
BEGIN
  SELECT * INTO m0 FROM bracket_get() WHERE round = 1 AND slot = 0;
  SELECT * INTO m1 FROM bracket_get() WHERE round = 1 AND slot = 1;
  PERFORM match_win(m0.id, m0.team_b);
  SELECT * INTO nxt FROM bracket_get() WHERE round = 2 AND slot = 0;
  ASSERT nxt.team_a = m0.team_b AND nxt.team_b IS NULL, 'slot 0 -> team_a';
END $$;
SELECT pg_temp.expect_err($q$SELECT match_win((SELECT id FROM bracket_get() WHERE round=2 AND slot=0), (SELECT team_a FROM bracket_get() WHERE round=2 AND slot=0))$q$, 'EC033');
SELECT pg_temp.expect_err($q$SELECT match_win((SELECT id FROM bracket_get() WHERE round=1 AND slot=1), (SELECT team_a FROM bracket_get() WHERE round=1 AND slot=0))$q$, 'EC033');
SELECT pg_temp.expect_err($q$SELECT match_win((SELECT id FROM bracket_get() WHERE round=1 AND slot=0), (SELECT team_a FROM bracket_get() WHERE round=1 AND slot=0))$q$, 'EC033');

-- 8. отмена: можно, пока следующий матч не сыгран; после — EC034
DO $$
DECLARE m0 record; m1 record; nxt record;
BEGIN
  SELECT * INTO m0 FROM bracket_get() WHERE round = 1 AND slot = 0;
  PERFORM match_undo(m0.id);
  ASSERT (SELECT winner FROM bracket_get() WHERE id = m0.id) IS NULL, 'undone';
  ASSERT (SELECT team_a FROM bracket_get() WHERE round = 2 AND slot = 0) IS NULL, 'removed from next';
  PERFORM match_win(m0.id, m0.team_a);
  SELECT * INTO m1 FROM bracket_get() WHERE round = 1 AND slot = 1;
  PERFORM match_win(m1.id, m1.team_a);
  SELECT * INTO nxt FROM bracket_get() WHERE round = 2 AND slot = 0;
  ASSERT nxt.team_a = m0.team_a AND nxt.team_b = m1.team_a, 'both in semifinal';
  PERFORM match_win(nxt.id, nxt.team_b);
END $$;
SELECT pg_temp.expect_err($q$SELECT match_undo((SELECT id FROM bracket_get() WHERE round=1 AND slot=0))$q$, 'EC034');

-- 9. доиграть до чемпиона
DO $$
DECLARE m record; fin record;
BEGIN
  FOR m IN SELECT * FROM bracket_get() WHERE round = 1 AND slot IN (2, 3) LOOP
    PERFORM match_win(m.id, m.team_a);
  END LOOP;
  SELECT * INTO m FROM bracket_get() WHERE round = 2 AND slot = 1;
  PERFORM match_win(m.id, m.team_a);
  SELECT * INTO fin FROM bracket_get() WHERE round = 3 AND slot = 0;
  PERFORM match_win(fin.id, fin.team_b);
  ASSERT (SELECT winner FROM bracket_get() WHERE round = 3 AND slot = 0) = fin.team_b, 'champion';
  ASSERT (SELECT team_b_name FROM bracket_get() WHERE round = 3 AND slot = 0) IS NOT NULL, 'names';
END $$;

-- 10. роль приложения не пишет в matches; функции вызывает
SET ROLE exotic_app;
SELECT pg_temp.expect_err($q$DELETE FROM matches$q$, '42501');
SELECT pg_temp.expect_err($q$UPDATE settings SET value = 'none' WHERE key = 'bracket_state'$q$, '42501');
DO $$ BEGIN
  ASSERT (SELECT count(*) FROM bracket_get()) = 8, 'app reads bracket (7 + third place)';
  ASSERT (SELECT count(*) FROM registrations_by_day(30)) >= 1, 'stats';
END $$;
RESET ROLE;

-- очистка для следующих тестов
DELETE FROM matches;
DELETE FROM teams;
UPDATE settings SET value = '1' WHERE key = 'registration_open';
UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
UPDATE settings SET value = '32' WHERE key = 'max_teams';
