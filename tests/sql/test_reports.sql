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
  UPDATE settings SET value = '32' WHERE key = 'max_teams';
  PERFORM register_team('RepA', 'Captain', '@cap_ra', '{"main":[]}', 881001, NULL);
  PERFORM register_team('RepB', 'Captain', '@cap_rb', '{"main":[]}', 881002, NULL);
  PERFORM register_team('RepC', 'Captain', '@cap_rc', '{"main":[]}', 881003, NULL);
  PERFORM register_team('RepD', 'Captain', '@cap_rd', '{"main":[]}', 881004, NULL);
  PERFORM set_registration(false); PERFORM bracket_build();
  PERFORM bracket_lock((SELECT max(id)::text FROM matches));
END $$;

DO $$
DECLARE m bigint; other bigint; r record; rid bigint;
BEGIN
  SELECT x.id INTO m FROM matches x JOIN teams t ON t.id IN (x.team_a, x.team_b) WHERE t.tg_id = 881001 AND x.round = 1;
  SELECT x.id INTO other FROM matches x WHERE x.round = 1 AND x.id <> m LIMIT 1;
  -- результат: только свой матч, только капитан, счёт без ничьей
  SELECT * INTO r FROM report_put(881001, 'result', m, 2, 1, '', 1);
  ASSERT r.replaced = false AND r.team_name = 'RepA', 'first report';
  SELECT * INTO r FROM report_put(881001, 'result', m, 1, 0, 'исправили', 1);
  ASSERT r.replaced = true, 'second report replaces the open one';
  ASSERT (SELECT count(*) FROM report_list() WHERE kind = 'result') = 1, 'one open result per match';
  ASSERT (SELECT score_my FROM report_list() WHERE kind = 'result') = 1, 'replaced score';
  PERFORM pg_temp.expect_err(format('SELECT report_put(881001, %L, %s, 1, 1, %L, 0)', 'result', m, ''), 'EC038');
  PERFORM pg_temp.expect_err(format('SELECT report_put(881001, %L, %s, 9, 0, %L, 0)', 'result', m, ''), 'EC038');
  PERFORM pg_temp.expect_err(format('SELECT report_put(881001, %L, %s, 1, 0, %L, 0)', 'result', other, ''), 'EC042');
  PERFORM pg_temp.expect_err(format('SELECT report_put(123, %L, %s, 1, 0, %L, 0)', 'result', m, ''), 'EC005');
  PERFORM pg_temp.expect_err(format('SELECT report_put(881001, %L, %s, 1, 0, %L, 0)', 'bogus', m, ''), 'EC004');
  -- апелляция: описание 10..1000 символов, не больше 3 открытых
  PERFORM pg_temp.expect_err(format('SELECT report_put(881001, %L, %s, NULL, NULL, %L, 0)', 'appeal', m, 'short'), 'EC004');
  PERFORM report_put(881001, 'appeal', m, NULL, NULL, 'Opponent used a smurf account', 2);
  PERFORM report_put(881001, 'appeal', m, NULL, NULL, 'Second appeal text here', 0);
  PERFORM report_put(881001, 'appeal', m, NULL, NULL, 'Third appeal text here', 0);
  PERFORM pg_temp.expect_err(format('SELECT report_put(881001, %L, %s, NULL, NULL, %L, 0)', 'appeal', m, 'Fourth appeal text'), 'EC043');
  -- закрытие: капитан получает tg и язык
  SELECT id INTO rid FROM report_list() WHERE kind = 'appeal' ORDER BY id LIMIT 1;
  SELECT * INTO r FROM report_close(rid, 'done');
  ASSERT r.tg_id = 881001 AND r.kind = 'appeal' AND r.lang = 'ru', 'close returns captain';
  PERFORM pg_temp.expect_err(format('SELECT report_close(%s, %L)', rid, 'done'), 'EC005');
  PERFORM pg_temp.expect_err(format('SELECT report_close(%s, %L)', (SELECT max(id) FROM report_list()), 'maybe'), 'EC004');
  -- результат нельзя заявить, когда победитель уже отмечен
  PERFORM match_win(m, (SELECT id FROM teams WHERE tg_id = 881001), false);
  PERFORM pg_temp.expect_err(format('SELECT report_put(881001, %L, %s, 1, 0, %L, 0)', 'result', m, ''), 'EC044');
  -- а апелляцию на сыгранный матч — можно
  PERFORM report_close((SELECT id FROM report_list() WHERE kind = 'appeal' ORDER BY id LIMIT 1), 'rejected');
  PERFORM report_put(881001, 'appeal', m, NULL, NULL, 'Appeal after the result', 0);
  ASSERT NOT has_table_privilege('exotic_app', 'captain_reports', 'SELECT'), 'no direct table access';
  ASSERT has_function_privilege('exotic_app', 'report_put(bigint,text,bigint,int,int,text,int)', 'EXECUTE'), 'app can report';
  ASSERT NOT has_function_privilege('public', 'report_list()', 'EXECUTE'), 'public cannot list';
  -- завершение турнира очищает заявки
  DELETE FROM matches; DELETE FROM teams;
  ASSERT (SELECT count(*) FROM report_list()) = 0, 'reports gone with teams';
  UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
  UPDATE settings SET value = '1' WHERE key = 'registration_open';
END $$;

-- файл регламента: file_id|имя|дата в одной настройке
DO $$ BEGIN
  ASSERT get_rules_file() = '', 'empty by default';
  PERFORM set_setting('rules_file', 'FID123|Reglament.pdf|27.12.2026');
  ASSERT get_rules_file() = 'FID123|Reglament.pdf|27.12.2026', 'stored';
  ASSERT has_function_privilege('exotic_app', 'get_rules_file()', 'EXECUTE'), 'app reads';
  ASSERT NOT has_function_privilege('public', 'get_rules_file()', 'EXECUTE'), 'public cannot';
  PERFORM set_setting('rules_file', '');
END $$;
