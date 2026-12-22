\set ON_ERROR_STOP 1
CREATE OR REPLACE FUNCTION pg_temp.expect_err(sql text, code text) RETURNS void AS $$
BEGIN
  BEGIN EXECUTE sql; EXCEPTION WHEN OTHERS THEN
    IF SQLSTATE = code THEN RETURN; END IF;
    RAISE EXCEPTION 'expected %, got % (%)', code, SQLSTATE, SQLERRM;
  END;
  RAISE EXCEPTION 'expected % for %', code, sql;
END $$ LANGUAGE plpgsql;

DO $$
DECLARE v_id bigint; r record;
BEGIN
  PERFORM register_team('Roster Team', 'Captain', '@cap', '{"main":[{"nick":"Old"}],"subs":[]}', 777001, 'cap');
  SELECT id INTO v_id FROM teams WHERE tg_id = 777001;
  SELECT * INTO r FROM update_team_roster(v_id, '{"main":[{"nick":"New"}],"subs":[]}');
  ASSERT r.team_name = 'Roster Team' AND r.tg_id = 777001, 'returns team for notification';
  ASSERT (SELECT players->'main'->0->>'nick' FROM teams WHERE id = v_id) = 'New', 'roster saved';
  -- работает и при закреплённой сетке: аккаунт могут потерять посреди турнира
  UPDATE settings SET value = 'locked' WHERE key = 'bracket_state';
  PERFORM update_team_roster(v_id, '{"main":[{"nick":"Locked"}],"subs":[]}');
  ASSERT (SELECT players->'main'->0->>'nick' FROM teams WHERE id = v_id) = 'Locked', 'editable when locked';
  UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
END $$;
SELECT pg_temp.expect_err($q$SELECT * FROM update_team_roster(999999, '{"main":[],"subs":[]}')$q$, 'EC005');
SELECT pg_temp.expect_err($q$SELECT * FROM update_team_roster((SELECT id FROM teams WHERE tg_id = 777001), '[]')$q$, 'EC004');
DELETE FROM teams WHERE tg_id = 777001;
