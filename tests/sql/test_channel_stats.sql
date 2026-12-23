\set ON_ERROR_STOP 1
DO $$
DECLARE r record;
BEGIN
  PERFORM channel_stats_put('@exotic_t', 120);
  PERFORM channel_stats_put('@exotic_t', 125);   -- в тот же день — обновляет
  ASSERT (SELECT count(*) FROM channel_stats_list('@exotic_t', 30)) = 1, 'one row per day';
  ASSERT (SELECT members FROM channel_stats_list('@exotic_t', 30)) = 125, 'latest value kept';
  INSERT INTO channel_stats (day, channel, members) VALUES ((now() AT TIME ZONE 'Asia/Tashkent')::date - 7, '@exotic_t', 100),
                                                           ((now() AT TIME ZONE 'Asia/Tashkent')::date - 40, '@exotic_t', 50),
                                                           ((now() AT TIME ZONE 'Asia/Tashkent')::date - 1, '@other', 9);
  ASSERT (SELECT count(*) FROM channel_stats_list('@exotic_t', 30)) = 2, 'window and channel filter';
  SELECT * INTO r FROM channel_stats_list('@exotic_t', 30) LIMIT 1;
  ASSERT r.members = 100, 'ordered by day';
  ASSERT NOT has_function_privilege('public', 'channel_stats_put(text,integer)', 'EXECUTE'), 'not public';
  DELETE FROM channel_stats;
END $$;
