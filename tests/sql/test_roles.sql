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
  IF NOT EXISTS (SELECT 1 FROM admins WHERE is_owner) THEN
    INSERT INTO admins (login, pw_hash, is_owner) VALUES ('boss_r', 'h', true);
  END IF;
  INSERT INTO admins (login, pw_hash) VALUES ('senior_r', 'h'), ('plain_r', 'h');
END $$;
-- роль назначает только главный, на себя/главного нельзя, неизвестная роль — ошибка
SELECT pg_temp.expect_err($q$SELECT admin_set_role((SELECT id FROM admins WHERE login='plain_r'), (SELECT id FROM admins WHERE login='senior_r'), 'senior')$q$, 'EC020');
SELECT pg_temp.expect_err($q$SELECT admin_set_role((SELECT id FROM admins WHERE is_owner), (SELECT id FROM admins WHERE is_owner), 'judge')$q$, 'EC021');
SELECT pg_temp.expect_err($q$SELECT admin_set_role((SELECT id FROM admins WHERE is_owner), (SELECT id FROM admins WHERE login='plain_r'), 'boss')$q$, 'EC040');
DO $$
DECLARE o bigint := (SELECT id FROM admins WHERE is_owner); s bigint := (SELECT id FROM admins WHERE login='senior_r');
BEGIN
  PERFORM admin_set_role(o, s, 'judge');
  PERFORM admin_set_role(o, s, 'senior');
  ASSERT (SELECT is_senior AND NOT is_judge FROM admin_by_id(s)), 'senior replaces judge';
  ASSERT (SELECT is_senior FROM admin_by_login('senior_r')) AND (SELECT is_senior FROM admin_list() WHERE id = s), 'visible';
  PERFORM admin_set_role(o, s, 'admin');
  ASSERT (SELECT NOT is_senior AND NOT is_judge FROM admin_by_id(s)), 'back to admin';
  PERFORM admin_set_role(o, s, 'senior');
END $$;
-- старший может завершить турнир, но не управлять админами; обычный — ни то, ни другое
SELECT pg_temp.expect_err($q$SELECT tournament_reset((SELECT id FROM admins WHERE login='plain_r'))$q$, 'EC020');
SELECT pg_temp.expect_err($q$SELECT admin_create((SELECT id FROM admins WHERE login='senior_r'), 'newbie_r', 'h')$q$, 'EC020');
SELECT pg_temp.expect_err($q$SELECT admin_delete((SELECT id FROM admins WHERE login='senior_r'), (SELECT id FROM admins WHERE login='plain_r'))$q$, 'EC020');
DO $$ BEGIN
  PERFORM tournament_reset((SELECT id FROM admins WHERE login='senior_r'));
  -- отключённый старший теряет права
  UPDATE admins SET active = false WHERE login = 'senior_r';
END $$;
SELECT pg_temp.expect_err($q$SELECT tournament_reset((SELECT id FROM admins WHERE login='senior_r'))$q$, 'EC020');
DELETE FROM admins WHERE login IN ('senior_r', 'plain_r', 'boss_r');
