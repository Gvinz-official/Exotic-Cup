-- Тесты расписания матчей, лобби, статусов доставки и настроек каналов. В конце база очищается.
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

-- Настройки каналов
DO $$ BEGIN
  ASSERT (SELECT tg_channel FROM get_settings()) = '', 'empty by default';
  PERFORM set_setting('tg_channel', '@exotic_cup');
  PERFORM set_setting('youtube_url', 'https://youtube.com/@exotic');
  ASSERT (SELECT tg_channel FROM get_settings()) = '@exotic_cup', 'saved';
  ASSERT (SELECT youtube_sponsor FROM get_settings()) = 'https://www.youtube.com/@HellDrinkersTV', 'sponsor seeded';
  PERFORM set_setting('youtube_sponsor', '');
  ASSERT (SELECT youtube_sponsor FROM get_settings()) = '', 'sponsor can be cleared';
END $$;
SELECT pg_temp.expect_err($q$SELECT set_setting('max_teams', '1')$q$, 'EC040');

-- 4 команды, закреплённая сетка
DO $$ BEGIN
  PERFORM register_team('Team ' || i, 'Cap' || i, '@cap' || i, '{}', 3000 + i, NULL) FROM generate_series(1, 4) i;
  PERFORM set_registration(false);
  PERFORM bracket_build();
  PERFORM bracket_lock((SELECT max(id)::text FROM matches));
  -- «соперник определился» проверяем отдельно (тест 1 и в конце), здесь помечаем остальные пары
  PERFORM notify_mark(q.match_id, 'opponent', 'ok', q.fp_opponent) FROM notify_queue() q
  WHERE NOT (q.round = 1 AND q.match_no = 1);
END $$;

-- 1. время назначается только матчу с обеими командами; очередь получает «время» и «напоминание»
SELECT pg_temp.expect_err($q$SELECT match_schedule((SELECT id FROM matches WHERE round = 2 AND slot = 0), now() + interval '1 day')$q$, 'EC033');
DO $$
DECLARE m bigint := (SELECT id FROM matches WHERE round = 1 AND slot = 0); q record;
BEGIN
  PERFORM match_schedule(m, now() + interval '1 day');
  SELECT * INTO q FROM notify_queue() WHERE match_id = m;
  ASSERT q.time_sent IS NULL AND q.reminder_sent IS NULL, 'both pending';
  ASSERT q.cap_a IS NOT NULL AND q.cap_b IS NOT NULL AND q.match_no = 1, 'captains and number';
  PERFORM notify_mark(m, 'time', 'ok', q.fp_time);
  PERFORM notify_mark(m, 'reminder', 'ok', q.fp_time);
  ASSERT q.opponent_sent IS NULL AND q.fp_opponent ~ '^[0-9]+:[0-9]+$', 'opponent pending after lock';
  PERFORM notify_mark(m, 'opponent', 'ok', q.fp_opponent);
  ASSERT NOT EXISTS (SELECT 1 FROM notify_queue() WHERE match_id = m), 'nothing pending';
  -- перенос: новое сообщение о времени и новое напоминание
  PERFORM match_schedule(m, now() + interval '2 days');
  SELECT * INTO q FROM notify_queue() WHERE match_id = m;
  ASSERT q.time_sent IS NULL AND q.reminder_sent IS NULL, 'reschedule resets';
  -- назначили меньше чем за 65 минут: напоминание не нужно
  PERFORM match_schedule(m, now() + interval '30 minutes');
  SELECT * INTO q FROM notify_queue() WHERE match_id = m;
  ASSERT q.reminder_sent = 'skip', 'late schedule skips reminder';
END $$;

-- 2. лобби: код, судья необязателен, время отправки; повторная отправка
DO $$
DECLARE m bigint := (SELECT id FROM matches WHERE round = 1 AND slot = 1); q record;
BEGIN
  PERFORM match_lobby(m, '325554', NULL, NULL);
  SELECT * INTO q FROM notify_queue() WHERE match_id = m;
  ASSERT q.lobby_code = '325554' AND q.referee IS NULL AND q.lobby_sent IS NULL, 'lobby pending';
  PERFORM notify_mark(m, 'lobby', 'fail', q.fp_lobby);
  ASSERT NOT EXISTS (SELECT 1 FROM notify_queue() WHERE match_id = m), 'fail is final';
  PERFORM match_resend(m, 'lobby');
  SELECT * INTO q FROM notify_queue() WHERE match_id = m;
  ASSERT q.lobby_sent IS NULL, 'resend re-queues';
  -- админ сменил код, пока шла отправка: старая отметка не должна закрыть новый код
  PERFORM match_lobby(m, '777777', 'Тимур', NULL);
  PERFORM notify_mark(m, 'lobby', 'ok', q.fp_lobby);
  ASSERT (SELECT lobby_sent FROM notify_queue() WHERE match_id = m) IS NULL, 'stale mark ignored';
  SELECT * INTO q FROM notify_queue() WHERE match_id = m;
  PERFORM notify_mark(m, 'lobby', 'ok', q.fp_lobby);
END $$;

-- 3. тех. победа → результат в очереди с пометкой; отмена после отправки → «отменён»
DO $$
DECLARE m record; q record;
BEGIN
  SELECT * INTO m FROM matches WHERE round = 1 AND slot = 1;
  PERFORM match_win(m.id, m.team_b, true);
  SELECT * INTO q FROM notify_queue() WHERE match_id = m.id;
  ASSERT q.technical AND q.winner_name IS NOT NULL AND q.result_sent IS NULL, 'tech result pending';
  PERFORM notify_mark(m.id, 'result', 'ok', q.fp_result);
  PERFORM match_undo(m.id);
  SELECT * INTO q FROM notify_queue() WHERE match_id = m.id;
  ASSERT q.result_sent = 'undo' AND NOT q.technical, 'cancel pending';
  PERFORM notify_mark(m.id, 'cancel', 'ok', q.fp_cancel);
  ASSERT (SELECT result_sent FROM matches WHERE id = m.id) IS NULL, 'cancel clears';
  PERFORM match_win(m.id, m.team_a);
END $$;

-- 3b. время в прошлом и сыгранному матчу назначить нельзя
SELECT pg_temp.expect_err($q$SELECT match_schedule((SELECT id FROM matches WHERE round = 1 AND slot = 0), now() - interval '1 hour')$q$, 'EC041');
SELECT pg_temp.expect_err($q$SELECT match_schedule((SELECT id FROM matches WHERE round = 1 AND slot = 1), now() + interval '1 day')$q$, 'EC033');
SELECT pg_temp.expect_err($q$SELECT match_lobby((SELECT id FROM matches WHERE round = 1 AND slot = 1), '1', NULL, NULL)$q$, 'EC033');
SELECT pg_temp.expect_err($q$SELECT match_lobby((SELECT id FROM matches WHERE round = 1 AND slot = 0), '1', NULL, now() - interval '1 day')$q$, 'EC041');

-- 4. нельзя отменить результат, если следующему матчу уже назначено время
DO $$
DECLARE m record; f bigint := (SELECT id FROM matches WHERE round = 2 AND slot = 0);
BEGIN
  SELECT * INTO m FROM matches WHERE round = 1 AND slot = 0;
  PERFORM match_win(m.id, m.team_a);
  PERFORM match_schedule(f, now() + interval '3 days');
END $$;
SELECT pg_temp.expect_err($q$SELECT match_undo((SELECT id FROM matches WHERE round = 1 AND slot = 0))$q$, 'EC034');
DO $$ BEGIN
  PERFORM match_schedule((SELECT id FROM matches WHERE round = 2 AND slot = 0), NULL);
  PERFORM match_undo((SELECT id FROM matches WHERE round = 1 AND slot = 0));
END $$;

-- 5. роль приложения: только через функции
SET ROLE exotic_app;
SELECT pg_temp.expect_err($q$UPDATE matches SET lobby_sent = 'ok'$q$, '42501');
DO $$ BEGIN
  ASSERT (SELECT count(*) FROM bracket_full()) = 4, 'app reads full bracket (3 + third place)';
END $$;
RESET ROLE;

-- очистка
DELETE FROM matches;
DELETE FROM teams;
UPDATE settings SET value = '1' WHERE key = 'registration_open';
UPDATE settings SET value = 'none' WHERE key = 'bracket_state';
UPDATE settings SET value = '' WHERE key IN ('tg_channel', 'youtube_url', 'youtube_sponsor');
