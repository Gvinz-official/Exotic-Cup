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
  PERFORM register_team('S1', 'Captain', '@cap_s1', '{"main":[]}', 993001, NULL);
  PERFORM register_team('S2', 'Captain', '@cap_s2', '{"main":[]}', 993002, NULL);
  PERFORM set_registration(false);
  PERFORM bracket_build();
  PERFORM bracket_lock((SELECT max(id)::text FROM matches));
  ASSERT (SELECT post_channel FROM get_settings()) = '', 'post channel off by default';
  PERFORM set_setting('post_channel', '@exotic_test');
  ASSERT (SELECT post_channel FROM get_settings()) = '@exotic_test', 'post channel saved';
END $$;
-- счёт только после победителя и только в пользу победителя
SELECT pg_temp.expect_err($q$SELECT match_score((SELECT id FROM matches LIMIT 1), 2, 1)$q$, 'EC033');
DO $$
DECLARE m matches;
BEGIN
  SELECT * INTO m FROM matches LIMIT 1;
  PERFORM match_win(m.id, m.team_b);
END $$;
SELECT pg_temp.expect_err($q$SELECT match_score((SELECT id FROM matches LIMIT 1), 2, 1)$q$, 'EC038');
SELECT pg_temp.expect_err($q$SELECT match_score((SELECT id FROM matches LIMIT 1), 1, 1)$q$, 'EC038');
SELECT pg_temp.expect_err($q$SELECT match_score((SELECT id FROM matches LIMIT 1), 0, 10)$q$, 'EC038');
DO $$
DECLARE r record;
BEGIN
  PERFORM match_score((SELECT id FROM matches LIMIT 1), 1, 2);
  PERFORM match_post_set((SELECT id FROM matches LIMIT 1), '@exotic_test:42');
  SELECT * INTO r FROM bracket_full() LIMIT 1;
  ASSERT r.score_a = 1 AND r.score_b = 2 AND r.post_ref = '@exotic_test:42', 'score and post saved';
  PERFORM match_undo(r.id);
  SELECT * INTO r FROM bracket_full() LIMIT 1;
  ASSERT r.score_a IS NULL AND r.score_b IS NULL AND r.post_ref IS NULL, 'undo clears score and post';
  PERFORM set_setting('post_channel', '');
  DELETE FROM matches; DELETE FROM teams;
  UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
  UPDATE settings SET value = '1' WHERE key = 'registration_open';
END $$;

-- режим стримера: настройка выключена по умолчанию и сохраняется
DO $$ BEGIN
  ASSERT (SELECT streamer_mode FROM get_settings()) = '0', 'streamer off by default';
  PERFORM set_setting('streamer_mode', '1');
  ASSERT (SELECT streamer_mode FROM get_settings()) = '1', 'streamer on';
  PERFORM set_setting('streamer_mode', '0');
END $$;
