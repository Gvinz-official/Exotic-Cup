\set ON_ERROR_STOP 1
CREATE OR REPLACE FUNCTION pg_temp.expect_err(sql text, code text) RETURNS void AS $$
BEGIN
  BEGIN EXECUTE sql; EXCEPTION WHEN OTHERS THEN
    IF SQLSTATE = code THEN RETURN; END IF;
    RAISE EXCEPTION 'expected %, got % (%)', code, SQLSTATE, SQLERRM;
  END;
  RAISE EXCEPTION 'expected % for %', code, sql;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION pg_temp.reset() RETURNS void AS $$
BEGIN
  DELETE FROM matches; DELETE FROM waitlist; DELETE FROM teams;
  UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
  UPDATE settings SET value = '1' WHERE key = 'registration_open';
  UPDATE settings SET value = '32' WHERE key = 'max_teams';
END $$ LANGUAGE plpgsql;

-- 3 команды: матча за 3-е место нет (в полуфинале пропуск — проигравшего не будет)
DO $$ BEGIN
  PERFORM pg_temp.reset();
  PERFORM register_team('T' || i, 'Captain', '@cap_t' || i, '{"main":[]}', 994000 + i, NULL) FROM generate_series(1, 3) i;
  PERFORM set_registration(false); PERFORM bracket_build();
  ASSERT (SELECT count(*) FROM matches) = 3, '3 teams: 2 semis + final';
END $$;

-- 4 команды: полуфиналы, финал и матч за 3-е место (последний раунд, слот 1)
DO $$
DECLARE s0 matches; s1 matches; third matches; fin matches; l0 bigint; l1 bigint;
BEGIN
  PERFORM pg_temp.reset();
  PERFORM register_team('Q' || i, 'Captain', '@cap_q' || i, '{"main":[]}', 995000 + i, NULL) FROM generate_series(1, 4) i;
  PERFORM set_registration(false); PERFORM bracket_build();
  ASSERT (SELECT count(*) FROM matches) = 4, '4 teams: 2 semis + final + third';
  ASSERT EXISTS (SELECT 1 FROM matches WHERE round = 2 AND slot = 1), 'third place match exists';
  PERFORM bracket_lock((SELECT max(id)::text FROM matches));
  SELECT * INTO s0 FROM matches WHERE round = 1 AND slot = 0;
  SELECT * INTO s1 FROM matches WHERE round = 1 AND slot = 1;
  PERFORM match_win(s0.id, s0.team_a); l0 := s0.team_b;
  PERFORM match_win(s1.id, s1.team_b); l1 := s1.team_a;
  SELECT * INTO third FROM matches WHERE round = 2 AND slot = 1;
  SELECT * INTO fin FROM matches WHERE round = 2 AND slot = 0;
  ASSERT third.team_a = l0 AND third.team_b = l1, 'semifinal losers go to third place';
  ASSERT fin.team_a = s0.team_a AND fin.team_b = s1.team_b, 'winners go to final';
  -- отмена полуфинала снимает проигравшего из матча за 3-е место
  PERFORM match_undo(s0.id);
  ASSERT (SELECT team_a FROM matches WHERE id = third.id) IS NULL, 'undo clears third place side';
  ASSERT (SELECT team_a FROM matches WHERE id = fin.id) IS NULL, 'undo clears final side';
  PERFORM match_win(s0.id, s0.team_a);
  -- сыгранный матч за 3-е место блокирует отмену полуфинала
  PERFORM match_win(third.id, l1);
  ASSERT (SELECT winner FROM matches WHERE id = third.id) = l1, 'third place played';
  -- ни финал, ни матч за 3-е место не толкают команды дальше
  PERFORM match_win(fin.id, s1.team_b);
  ASSERT (SELECT count(*) FROM matches) = 4, 'no extra rounds';
END $$;
SELECT pg_temp.expect_err($q$SELECT match_undo((SELECT id FROM matches WHERE round = 1 AND slot = 0))$q$, 'EC034');
DO $$ BEGIN
  PERFORM match_undo((SELECT id FROM matches WHERE round = 2 AND slot = 1));
  PERFORM match_schedule((SELECT id FROM matches WHERE round = 2 AND slot = 1), now() + interval '1 day');
END $$;
SELECT pg_temp.expect_err($q$SELECT match_undo((SELECT id FROM matches WHERE round = 1 AND slot = 0))$q$, 'EC034');

-- очереди уведомлений и напоминаний знают, что это матч за 3-е место
DO $$ BEGIN
  ASSERT (SELECT bool_or(is_third) FROM notify_queue()), 'notify_queue marks third';
  ASSERT (SELECT is_third FROM admin_alert_queue() LIMIT 1), 'alert queue marks third';
  ASSERT (SELECT count(*) FROM bracket_full() WHERE round = 2) = 2, 'bracket_full has both final-round matches';
END $$;

-- 18 команд: 32 матча (31 + матч за 3-е место)
DO $$ BEGIN
  PERFORM pg_temp.reset();
  PERFORM register_team('B' || i, 'Captain', '@cap_b' || i, '{"main":[]}', 996000 + i, NULL) FROM generate_series(1, 18) i;
  PERFORM set_registration(false); PERFORM bracket_build();
  ASSERT (SELECT count(*) FROM matches) = 32, '18 teams: 31 + third';
  ASSERT EXISTS (SELECT 1 FROM matches WHERE round = 5 AND slot = 1), 'third in round 5';
  PERFORM pg_temp.reset();
END $$;
