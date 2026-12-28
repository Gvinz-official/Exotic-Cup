\set ON_ERROR_STOP 1
CREATE OR REPLACE FUNCTION pg_temp.expect_err(sql text, code text) RETURNS void AS $$
BEGIN
  BEGIN EXECUTE sql; EXCEPTION WHEN OTHERS THEN
    IF SQLSTATE = code THEN RETURN; END IF;
    RAISE EXCEPTION 'expected %, got % (%)', code, SQLSTATE, SQLERRM;
  END;
  RAISE EXCEPTION 'expected % for %', code, sql;
END $$ LANGUAGE plpgsql;

DO $$ BEGIN
  DELETE FROM matches; DELETE FROM waitlist; DELETE FROM teams;
  UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
  UPDATE settings SET value = '1' WHERE key = 'registration_open';
  PERFORM register_team('B5A', 'Captain', '@cap_b5a', '{"main":[]}', 551001, NULL);
  PERFORM register_team('B5B', 'Captain', '@cap_b5b', '{"main":[]}', 551002, NULL);
  PERFORM register_team('B5C', 'Captain', '@cap_b5c', '{"main":[]}', 551003, NULL);
  PERFORM register_team('B5D', 'Captain', '@cap_b5d', '{"main":[]}', 551004, NULL);
  PERFORM set_registration(false); PERFORM bracket_build();
  PERFORM bracket_lock((SELECT max(id)::text FROM matches));
END $$;

DO $$
DECLARE m1 bigint := (SELECT id FROM matches WHERE round = 1 AND slot = 0);
        m2 bigint := (SELECT id FROM matches WHERE round = 1 AND slot = 1);
        fin bigint := (SELECT id FROM matches WHERE round = 2 AND slot = 0);
        q record; a record; wid bigint;
BEGIN
  -- соперник определился: пары первого раунда в очереди, финал — когда обе команды известны
  ASSERT (SELECT count(*) FROM notify_queue() WHERE opponent_sent IS NULL) = 2, 'round 1 pairs pending';
  PERFORM notify_mark(x.match_id, 'opponent', 'ok', x.fp_opponent) FROM notify_queue() x;
  wid := (SELECT team_a FROM matches WHERE id = m1);
  PERFORM match_win(m1, wid, false);
  ASSERT (SELECT decided_at FROM matches WHERE id = m1) IS NOT NULL, 'decided_at set';
  ASSERT (SELECT decided_at FROM bracket_full() WHERE id = m1) IS NOT NULL, 'decided_at exposed';
  ASSERT NOT EXISTS (SELECT 1 FROM notify_queue() WHERE match_id = fin), 'final has one team only';
  PERFORM match_win(m2, (SELECT team_b FROM matches WHERE id = m2), false);
  SELECT * INTO q FROM notify_queue() WHERE match_id = fin;
  ASSERT q.opponent_sent IS NULL AND q.fp_opponent = (SELECT team_a || ':' || team_b FROM matches WHERE id = fin), 'final opponent pending';
  PERFORM notify_mark(fin, 'opponent', 'ok', q.fp_opponent);
  ASSERT NOT EXISTS (SELECT 1 FROM notify_queue() WHERE match_id = fin), 'final opponent sent';
  -- отмена результата снимает время решения
  PERFORM match_undo(m2);
  ASSERT (SELECT decided_at FROM matches WHERE id = m2) IS NULL, 'decided_at cleared';
  PERFORM match_win(m2, (SELECT team_b FROM matches WHERE id = m2), false);
  -- напоминание «ТП?»: команды и отметка
  PERFORM match_schedule(fin, now() + interval '1 hour');
  SELECT * INTO a FROM admin_alert_queue() WHERE match_id = fin;
  ASSERT a.team_a IS NOT NULL AND a.team_b IS NOT NULL AND a.alert_tp IS NULL, 'tp alert fields';
  PERFORM admin_alert_mark(fin, 'tp', a.fp);
  ASSERT (SELECT alert_tp FROM admin_alert_queue() WHERE match_id = fin) = a.fp, 'tp marked';
END $$;

-- админ из Telegram: только с подтверждённой 2FA и активный
DO $$
DECLARE aid bigint;
BEGIN
  INSERT INTO admins (login, pw_hash) VALUES ('tgadmin', 'x') RETURNING id INTO aid;
  ASSERT NOT EXISTS (SELECT 1 FROM admin_by_tg(777001)), 'no 2fa yet';
  PERFORM admin_set_2fa(aid, true, 777001);
  ASSERT (SELECT login FROM admin_by_tg(777001)) = 'tgadmin', 'found by tg';
  UPDATE admins SET active = false WHERE id = aid;
  ASSERT NOT EXISTS (SELECT 1 FROM admin_by_tg(777001)), 'inactive ignored';
  DELETE FROM admins WHERE id = aid;
  ASSERT NOT has_function_privilege('public', 'admin_by_tg(bigint)', 'EXECUTE'), 'public cannot';
END $$;

-- отложенные посты
DO $$
DECLARE p1 bigint; p2 bigint; got record;
BEGIN
  DELETE FROM scheduled_posts;
  PERFORM pg_temp.expect_err($q$SELECT sched_add(now() - interval '1 hour', 'x', NULL, false, NULL, 'boss')$q$, 'EC045');
  PERFORM pg_temp.expect_err($q$SELECT sched_add(now() + interval '40 days', 'x', NULL, false, NULL, 'boss')$q$, 'EC045');
  PERFORM pg_temp.expect_err($q$SELECT sched_add(now() + interval '1 hour', '  ', NULL, false, NULL, 'boss')$q$, 'EC004');
  p1 := sched_add(now() + interval '1 hour', 'Final soon', NULL, false, NULL, 'boss');
  p2 := sched_add(now() + interval '2 hours', '', 'FILEID', true, 'plan.png', 'boss');
  ASSERT sched_next() BETWEEN now() + interval '59 minutes' AND now() + interval '61 minutes', 'next';
  ASSERT NOT EXISTS (SELECT 1 FROM sched_take_due()), 'nothing due yet';
  UPDATE scheduled_posts SET post_at = now() - interval '1 second' WHERE id = p1;
  SELECT * INTO got FROM sched_take_due();
  ASSERT got.id = p1 AND got.body = 'Final soon', 'due taken';
  ASSERT NOT EXISTS (SELECT 1 FROM sched_take_due()), 'not taken twice';
  PERFORM sched_done(p1, true);
  ASSERT (SELECT status FROM sched_list() WHERE id = p1) = 'sent', 'sent';
  PERFORM sched_cancel(p2);
  PERFORM pg_temp.expect_err(format('SELECT sched_cancel(%s)', p2), 'EC005');
  ASSERT sched_next() IS NULL, 'nothing pending';
  ASSERT NOT has_table_privilege('exotic_app', 'scheduled_posts', 'SELECT'), 'no direct table';
  DELETE FROM scheduled_posts; DELETE FROM matches; DELETE FROM teams;
  UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
  UPDATE settings SET value = '1' WHERE key = 'registration_open';
END $$;

-- группа капитанов: id|название в одной настройке
DO $$ BEGIN
  ASSERT get_captain_group() = '', 'empty by default';
  PERFORM set_setting('captain_group', '-1001234567890|Captains Exotic Cup Winter Edition');
  ASSERT get_captain_group() = '-1001234567890|Captains Exotic Cup Winter Edition', 'stored';
  ASSERT has_function_privilege('exotic_app', 'get_captain_group()', 'EXECUTE'), 'app reads';
  ASSERT NOT has_function_privilege('public', 'get_captain_group()', 'EXECUTE'), 'public cannot';
  PERFORM set_setting('captain_group', '');
END $$;

-- ручная отметка «в группе / нет»
DO $$
DECLARE tid bigint;
BEGIN
  PERFORM register_team('GrpT', 'Captain', '@cap_grp', '{"main":[]}', 661001, NULL);
  tid := (SELECT id FROM teams WHERE tg_id = 661001);
  ASSERT NOT EXISTS (SELECT 1 FROM group_marks()), 'no marks';
  PERFORM team_group_mark(tid, 'in');
  ASSERT (SELECT mark FROM group_marks() WHERE team_id = tid) = 'in', 'marked in';
  PERFORM team_group_mark(tid, 'out');
  ASSERT (SELECT mark FROM group_marks() WHERE team_id = tid) = 'out', 'marked out';
  PERFORM team_group_mark(tid, NULL);
  ASSERT NOT EXISTS (SELECT 1 FROM group_marks() WHERE team_id = tid), 'mark cleared';
  PERFORM pg_temp.expect_err(format('SELECT team_group_mark(%s, %L)', tid, 'maybe'), 'EC004');
  PERFORM pg_temp.expect_err('SELECT team_group_mark(999999, ''in'')', 'EC005');
  ASSERT has_function_privilege('exotic_app', 'team_group_mark(bigint,text)', 'EXECUTE'), 'app can mark';
  ASSERT NOT has_function_privilege('public', 'group_marks()', 'EXECUTE'), 'public cannot';
  DELETE FROM teams WHERE id = tid;
END $$;
