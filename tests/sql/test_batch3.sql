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
END $$;

-- язык капитана: по умолчанию ru, меняется и в команде, и в резерве
DO $$ BEGIN
  PERFORM register_team('Lang1', 'Captain', '@cap_l1', '{"main":[]}', 997001, NULL);
  ASSERT (SELECT lang FROM list_teams() WHERE tg_id = 997001) = 'ru', 'default ru';
  PERFORM team_set_lang(997001, 'uz');
  ASSERT (SELECT lang FROM list_teams() WHERE tg_id = 997001) = 'uz', 'set uz';
  PERFORM team_set_lang(997001, 'xx');
  ASSERT (SELECT lang FROM list_teams() WHERE tg_id = 997001) = 'uz', 'unknown ignored';
  PERFORM set_max_teams(1);
  PERFORM waitlist_join('Lang2', 'Captain', '@cap_l2', '{"main":[]}', 997002, NULL);
  PERFORM team_set_lang(997002, 'uz');
  ASSERT lang_of(997002) = 'uz', 'lang_of reads waitlist';
  ASSERT lang_of(997001) = 'uz', 'lang_of reads team';
  ASSERT lang_of(123) = 'ru', 'lang_of default';
  PERFORM delete_team((SELECT id FROM teams WHERE tg_id = 997001));
  PERFORM waitlist_promote((SELECT id FROM waitlist_list() LIMIT 1));
  ASSERT (SELECT lang FROM list_teams() WHERE tg_id = 997002) = 'uz', 'lang survives promotion';
  PERFORM set_max_teams(32);
END $$;

-- тексты: правила до 3500 символов, призы, отметка о посте итогов
DO $$ BEGIN
  PERFORM set_setting('rules_ru', repeat('r', 3000));
  ASSERT char_length((SELECT rules_ru FROM get_texts())) = 3000, 'long rules kept';
  PERFORM set_setting('rules_uz', 'Qoidalar');
  PERFORM set_setting('prize_1', '5 000 💎');
  PERFORM set_setting('podium_ref', '@c:9');
  ASSERT (SELECT rules_uz FROM get_texts()) = 'Qoidalar' AND (SELECT prize_1 FROM get_texts()) = '5 000 💎', 'texts';
  ASSERT (SELECT podium_ref FROM get_texts()) = '@c:9', 'podium ref';
  PERFORM set_setting('tg_channel', repeat('x', 300));
  ASSERT char_length((SELECT tg_channel FROM get_settings())) = 200, 'others still capped at 200';
  PERFORM set_setting('tg_channel', '');
END $$;

-- уведомления знают язык капитанов
DO $$ BEGIN
  PERFORM register_team('Lang3', 'Captain', '@cap_l3', '{"main":[]}', 997003, NULL);
  PERFORM set_registration(false); PERFORM bracket_build();
  PERFORM bracket_lock((SELECT max(id)::text FROM matches));
  PERFORM match_schedule((SELECT id FROM matches WHERE team_a IS NOT NULL AND team_b IS NOT NULL LIMIT 1), now() + interval '1 day');
  ASSERT EXISTS (SELECT 1 FROM notify_queue() WHERE 'uz' IN (lang_a, lang_b)), 'notify queue has langs';
END $$;

-- архив: завершение сохраняет турнир в той же транзакции, сбрасывает отметку поста итогов
DO $$
DECLARE owner bigint; aid bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM admins WHERE is_owner) THEN
    INSERT INTO admins (login, pw_hash, is_owner) VALUES ('boss_a', 'h', true);
  END IF;
  SELECT id INTO owner FROM admins WHERE is_owner;
  PERFORM tournament_reset(owner, '{"title":"EXOTIC CUP Winter Edition","champion":"Lang2","second":"Lang3","third":null,"teams":[{"team_name":"Lang2"}],"matches":[]}'::jsonb);
  ASSERT (SELECT count(*) FROM teams) = 0, 'reset done';
  ASSERT (SELECT podium_ref FROM get_texts()) = '', 'podium ref cleared';
  SELECT id INTO aid FROM archive_list() LIMIT 1;
  ASSERT (SELECT title FROM archive_list() WHERE id = aid) = 'EXOTIC CUP Winter Edition', 'archived title';
  ASSERT (SELECT champion FROM archive_list() WHERE id = aid) = 'Lang2' AND (SELECT teams_count FROM archive_list() WHERE id = aid) = 1, 'podium + count';
  ASSERT (SELECT data->'teams'->0->>'team_name' FROM archive_get(aid)) = 'Lang2', 'data stored';
  -- без архива (пустой турнир) — тоже работает
  PERFORM tournament_reset(owner);
  ASSERT (SELECT count(*) FROM archive_list()) = 1, 'no archive without payload';
  DELETE FROM tournament_archive; DELETE FROM admins WHERE login = 'boss_a';
END $$;
