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
  PERFORM register_team('Alpha', 'Captain A', '@cap_a', '{"main":[{"nick":"A1"}],"subs":[]}', 880001, 'a');
  PERFORM register_team('Bravo', 'Captain B', '@cap_b', '{"main":[{"nick":"B1"}],"subs":[]}', 880002, 'b');
END $$;

-- Чек-ин: закрыт по умолчанию, старт обнуляет отметки
SELECT pg_temp.expect_err($q$SELECT team_checkin(880001)$q$, 'EC006');
DO $$ BEGIN
  ASSERT (SELECT checkin_open FROM get_settings()) = '0', 'closed by default';
  PERFORM checkin_start();
  ASSERT (SELECT checkin_open FROM get_settings()) = '1', 'opened';
  ASSERT team_checkin(880001) = 'Alpha', 'returns team name';
  ASSERT team_checkin(880001) = 'Alpha', 'idempotent';
  ASSERT (SELECT checked_in FROM list_teams() WHERE tg_id = 880001) IS NOT NULL, 'marked';
  ASSERT (SELECT checked_in FROM list_teams() WHERE tg_id = 880002) IS NULL, 'other not marked';
  PERFORM checkin_start();
  ASSERT (SELECT count(*) FROM list_teams() WHERE checked_in IS NOT NULL) = 0, 'restart clears';
  PERFORM checkin_stop();
  ASSERT (SELECT checkin_open FROM get_settings()) = '0', 'stopped';
END $$;
SELECT pg_temp.expect_err($q$SELECT team_checkin(123)$q$, 'EC006');
DO $$ BEGIN PERFORM checkin_start(); END $$;
SELECT pg_temp.expect_err($q$SELECT team_checkin(123)$q$, 'EC005');
DO $$ BEGIN PERFORM checkin_stop(); END $$;

-- Запрос замены: один на команду, повторный заменяет прежний
SELECT pg_temp.expect_err($q$SELECT roster_request_put(123, '{"main":[],"subs":[]}')$q$, 'EC005');
DO $$
DECLARE r record; v_b bigint;
BEGIN
  ASSERT roster_request_put(880001, '{"main":[{"nick":"X"}],"subs":[]}') = 'Alpha', 'put';
  ASSERT roster_request_put(880001, '{"main":[{"nick":"A2"}],"subs":[]}') = 'Alpha', 'replace';
  ASSERT (SELECT count(*) FROM roster_request_list()) = 1, 'one per team';
  SELECT * INTO r FROM roster_request_list();
  ASSERT r.team_name = 'Alpha' AND r.players->'main'->0->>'nick' = 'A1'
         AND r.requested->'main'->0->>'nick' = 'A2', 'old and new roster';
  ASSERT (SELECT pending FROM roster_request_mine(880001)) IS NOT NULL, 'captain sees pending';
  SELECT * INTO r FROM roster_request_approve(r.team_id);
  ASSERT r.tg_id = 880001 AND r.old_players->'main'->0->>'nick' = 'A1', 'approve returns old';
  ASSERT (SELECT players->'main'->0->>'nick' FROM teams WHERE tg_id = 880001) = 'A2', 'applied';
  ASSERT (SELECT count(*) FROM roster_request_list()) = 0, 'request removed';
  PERFORM roster_request_put(880002, '{"main":[{"nick":"Z"}],"subs":[]}');
  SELECT id INTO v_b FROM teams WHERE tg_id = 880002;
  ASSERT (SELECT tg_id FROM roster_request_reject(v_b)) = 880002, 'reject returns captain';
  ASSERT (SELECT players->'main'->0->>'nick' FROM teams WHERE tg_id = 880002) = 'B1', 'not applied';
  ASSERT (SELECT count(*) FROM roster_request_list()) = 0, 'rejected removed';
END $$;
SELECT pg_temp.expect_err($q$SELECT * FROM roster_request_approve(999999)$q$, 'EC005');

-- Завершение турнира: только главный админ; админы и каналы остаются
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM admins WHERE is_owner) THEN
    INSERT INTO admins (login, pw_hash, is_owner) VALUES ('boss_t', 'h', true);
  END IF;
  INSERT INTO admins (login, pw_hash, is_owner) VALUES ('helper_t', 'h', false);
  PERFORM roster_request_put(880002, '{"main":[{"nick":"Z"}],"subs":[]}');
END $$;
SELECT pg_temp.expect_err($q$SELECT tournament_reset((SELECT id FROM admins WHERE login = 'helper_t'))$q$, 'EC020');
DO $$ BEGIN
  PERFORM set_registration(false);
  PERFORM bracket_build();
  PERFORM tournament_reset((SELECT id FROM admins WHERE is_owner));
  ASSERT (SELECT count(*) FROM teams) = 0, 'teams gone';
  ASSERT (SELECT count(*) FROM matches) = 0, 'matches gone';
  ASSERT (SELECT count(*) FROM roster_request_list()) = 0, 'requests gone';
  ASSERT (SELECT bracket_state FROM tournament_info()) = 'none', 'bracket reset';
  ASSERT (SELECT registration_open FROM tournament_info()), 'registration reopened';
  ASSERT (SELECT count(*) FROM admins WHERE is_owner OR login = 'helper_t') = 2, 'admins kept';
  PERFORM register_team('Fresh', 'Captain F', '@cap_f', '{"main":[],"subs":[]}', 880003, 'f');
  ASSERT (SELECT id FROM teams WHERE tg_id = 880003) = 1, 'numbering restarts';
  DELETE FROM teams; DELETE FROM admins WHERE login IN ('boss_t', 'helper_t');
END $$;
