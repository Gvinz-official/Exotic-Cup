\set ON_ERROR_STOP 1
CREATE OR REPLACE FUNCTION pg_temp.expect_err(sql text, code text) RETURNS void AS $$
BEGIN
  BEGIN EXECUTE sql; EXCEPTION WHEN OTHERS THEN
    IF SQLSTATE = code THEN RETURN; END IF;
    RAISE EXCEPTION 'expected %, got % (%)', code, SQLSTATE, SQLERRM;
  END;
  RAISE EXCEPTION 'expected % for %', code, sql;
END $$ LANGUAGE plpgsql;

-- Судья: ставит только главный, на главного нельзя, видно в admin_by_id / admin_list
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM admins WHERE is_owner) THEN
    INSERT INTO admins (login, pw_hash, is_owner) VALUES ('boss_j', 'h', true);
  END IF;
  INSERT INTO admins (login, pw_hash) VALUES ('ref_j', 'h'), ('other_j', 'h');
END $$;
SELECT pg_temp.expect_err($q$SELECT admin_set_judge((SELECT id FROM admins WHERE login='other_j'), (SELECT id FROM admins WHERE login='ref_j'), true)$q$, 'EC020');
SELECT pg_temp.expect_err($q$SELECT admin_set_judge((SELECT id FROM admins WHERE is_owner), (SELECT id FROM admins WHERE is_owner), true)$q$, 'EC021');
SELECT pg_temp.expect_err($q$SELECT admin_set_judge((SELECT id FROM admins WHERE is_owner), 999999, true)$q$, 'EC023');
DO $$ BEGIN
  PERFORM admin_set_judge((SELECT id FROM admins WHERE is_owner), (SELECT id FROM admins WHERE login='ref_j'), true);
  ASSERT (SELECT is_judge FROM admin_by_id((SELECT id FROM admins WHERE login='ref_j'))), 'judge set';
  ASSERT (SELECT is_judge FROM admin_by_login('ref_j')), 'judge via login';
  ASSERT (SELECT is_judge FROM admin_list() WHERE login='ref_j'), 'judge in list';
  ASSERT NOT (SELECT is_judge FROM admin_list() WHERE login='other_j'), 'others not judges';
  DELETE FROM admins WHERE login IN ('ref_j', 'other_j', 'boss_j');
END $$;

-- Заметки к командам
DO $$
DECLARE v bigint;
BEGIN
  PERFORM register_team('Note Team', 'Captain N', '@cap_n', '{"main":[],"subs":[]}', 990001, NULL);
  SELECT id INTO v FROM teams WHERE tg_id = 990001;
  PERFORM set_team_note(v, '  опоздали на 10 минут  ');
  ASSERT (SELECT note FROM team_notes() WHERE team_id = v) = 'опоздали на 10 минут', 'note saved trimmed';
  PERFORM set_team_note(v, '');
  ASSERT NOT EXISTS (SELECT 1 FROM team_notes() WHERE team_id = v), 'empty clears';
  DELETE FROM teams WHERE id = v;
END $$;
SELECT pg_temp.expect_err($q$SELECT set_team_note(999999, 'x')$q$, 'EC005');

-- Лист ожидания: при полном турнире, очередь соблюдается, нельзя дважды
DO $$ BEGIN
  PERFORM set_max_teams(2);
  PERFORM register_team('W1', 'Captain', '@cap_w1', '{"main":[]}', 991001, NULL);
  PERFORM register_team('W2', 'Captain', '@cap_w2', '{"main":[]}', 991002, NULL);
END $$;
SELECT pg_temp.expect_err($q$SELECT * FROM register_team('W3', 'Captain', '@cap_w3', '{"main":[]}', 991003, NULL)$q$, 'EC001');
DO $$ BEGIN
  ASSERT waitlist_join('W3', 'Captain', '@cap_w3', '{"main":[]}', 991003, 'w3') = 1, 'first in queue';
  ASSERT waitlist_join('W4', 'Captain', '@cap_w4', '{"main":[]}', 991004, NULL) = 2, 'second in queue';
  ASSERT (SELECT pos FROM waitlist_mine(991004)) = 2, 'captain sees position';
  ASSERT waitlist_count() = 2, 'count';
END $$;
SELECT pg_temp.expect_err($q$SELECT waitlist_join('W3b', 'Captain', '@cap_w3', '{"main":[]}', 991003, NULL)$q$, 'EC007');
SELECT pg_temp.expect_err($q$SELECT waitlist_join('w1', 'Captain', '@cap_x', '{"main":[]}', 991009, NULL)$q$, 'EC002');
SELECT pg_temp.expect_err($q$SELECT waitlist_join('Wx', 'Captain', '@cap_x', '{"main":[]}', 991001, NULL)$q$, 'EC003');
SELECT pg_temp.expect_err($q$SELECT * FROM register_team('W3c', 'Captain', '@cap_w3', '{"main":[]}', 991003, NULL)$q$, 'EC007');
-- место освободилось, но очередь не пуста: новичок идёт в резерв, а не вперёд очереди
DO $$ BEGIN PERFORM delete_team((SELECT id FROM teams WHERE tg_id = 991002)); END $$;
SELECT pg_temp.expect_err($q$SELECT * FROM register_team('W5', 'Captain', '@cap_w5', '{"main":[]}', 991005, NULL)$q$, 'EC001');
DO $$
DECLARE r record;
BEGIN
  SELECT * INTO r FROM waitlist_promote((SELECT id FROM waitlist_list() WHERE pos = 1));
  ASSERT r.tg_id = 991003 AND r.team_name = 'W3' AND r.place = 2, 'promoted first';
  ASSERT EXISTS (SELECT 1 FROM teams WHERE tg_id = 991003 AND tg_username = 'w3'), 'moved to teams';
  ASSERT (SELECT pos FROM waitlist_mine(991004)) = 1, 'queue moved up';
END $$;
SELECT pg_temp.expect_err($q$SELECT * FROM waitlist_promote((SELECT id FROM waitlist_list() WHERE pos = 1))$q$, 'EC001');
DO $$
DECLARE r record;
BEGIN
  SELECT * INTO r FROM waitlist_remove((SELECT id FROM waitlist_list() WHERE pos = 1));
  ASSERT r.tg_id = 991004, 'removed returns captain';
  ASSERT waitlist_count() = 0, 'queue empty';
  PERFORM set_max_teams(32);
END $$;
SELECT pg_temp.expect_err($q$SELECT * FROM waitlist_remove(999999)$q$, 'EC005');

-- Напоминания админам: только запланированные несыгранные матчи, отметка с отпечатком времени
DO $$
DECLARE m bigint; r record;
BEGIN
  PERFORM register_team('W6', 'Captain', '@cap_w6', '{"main":[]}', 991006, NULL);
  PERFORM set_registration(false);
  PERFORM bracket_build();
  PERFORM bracket_lock((SELECT max(id)::text FROM matches));
  SELECT id INTO m FROM matches WHERE team_a IS NOT NULL AND team_b IS NOT NULL LIMIT 1;
  ASSERT NOT EXISTS (SELECT 1 FROM admin_alert_queue()), 'nothing without time';
  PERFORM match_schedule(m, now() + interval '2 hours');
  SELECT * INTO r FROM admin_alert_queue();
  ASSERT r.match_id = m AND r.alert_late IS NULL AND r.lobby_code IS NULL AND r.fp IS NOT NULL, 'queued';
  PERFORM admin_alert_mark(m, 'late', r.fp);
  ASSERT (SELECT alert_late FROM admin_alert_queue()) = r.fp, 'marked';
  PERFORM match_schedule(m, now() + interval '3 hours');
  ASSERT (SELECT alert_late FROM admin_alert_queue()) IS DISTINCT FROM (SELECT fp FROM admin_alert_queue()), 'reschedule re-arms';
  PERFORM match_win(m, (SELECT team_a FROM matches WHERE id = m));
  ASSERT NOT EXISTS (SELECT 1 FROM admin_alert_queue() WHERE match_id = m), 'played match leaves queue';
END $$;
SELECT pg_temp.expect_err($q$SELECT admin_alert_mark(1, 'oops', 'x')$q$, 'EC040');
DO $$ BEGIN
  PERFORM tournament_reset((SELECT id FROM admins WHERE is_owner LIMIT 1));
EXCEPTION WHEN OTHERS THEN
  DELETE FROM matches; DELETE FROM waitlist; DELETE FROM teams;
  UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
  UPDATE settings SET value = '1' WHERE key = 'registration_open';
END $$;
