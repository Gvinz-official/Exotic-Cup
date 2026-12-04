# Subscriptions and Notifications Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Проверка подписок перед регистрацией и уведомления капитанов (регистрация, время, напоминание, лобби, результат, отмена, ТП).

**Architecture:** Статусы доставки — колонки `matches`; очередь — SQL `notify_queue()`; Python `notifier.py` (чистые `due_items`/`render` + асинхронный цикл, будится `poke()` и спит до ближайшего события, максимум 6 ч). Telegram-вызовы — `notify.py`. Настройки каналов — `settings`.

**Tech Stack:** как в проекте. Ташкент = UTC+5 фиксированно.

**Spec:** `docs/superpowers/specs/2026-12-04-subscriptions-and-notifications-design.md`

## Global Constraints
- Статусы доставки: NULL (ждёт), `ok`, `fail`, `skip`, для результата ещё `undo` (ждёт «отменён»).
- Напоминание: за 60 мин; если матч назначен менее чем за 65 мин — `skip`; если матч уже начался — `skip`.
- Ошибки: EC033 (нет обеих команд), EC034 (отмена при назначенном времени/лобби следующего матча), EC040 (неизвестная настройка).
- Канал: `^@[A-Za-z0-9_]{5,32}$` после нормализации `t.me/x`, `https://t.me/x`, `x`; YouTube: `https://(www.|m.)?youtube.com/...` или `https://youtu.be/...`.
- Код лобби ≤ 64, судья ≤ 60 символов. Публичная сетка не содержит кода лобби.

## Review Focus
1. Перезапуск: всё со статусом `ok`/`fail`/`skip` не отправляется повторно (тест `due_items`).
2. Перенос времени: новое сообщение о времени + новое напоминание (SQL-тест).
3. Отмена после отправленного результата → `undo` → «отменён» (SQL + тест render).
4. Проверка канала недоступна → регистрация проходит (тест `subscription_gate`).
5. Название команды с `<b>` в сообщении — текст как есть (render без HTML).

---
### Task 1: SQL
`schema.sql`: колонки `matches`; настройки `tg_channel`, `youtube_url`; `get_settings()`, `set_setting(key, value)`; `match_schedule(id, ts)`, `match_lobby(id, code, referee, at)`, `match_win(id, team, technical)` (DROP 2-арг), `match_undo` (EC034 при расписании следующего; `ok`→`undo`), `notify_queue()`, `notify_mark(id, kind, status)`, `match_resend(id, kind)`; `bracket_get()` расширен через новую `bracket_full()`. Тесты `tests/sql/test_notify.sql`.

### Task 2: notifier.py + notify.py
`due_items(rows, now) -> list[Item(due, kind, row)]`, `render(kind, row) -> str`, `fmt_time(ts) -> "5 декабря, 21:40"`, `class Notifier(store, send, clock)` с `poke()`, `run()`; `notify.send_text`, `notify.channel_member(token, channel, user_id) -> bool|None`, `notify.bot_is_channel_admin(token, channel) -> str|None`; `settings_rules.normalize_channel/normalize_youtube`. Тесты `tests/test_notifier.py`, `tests/test_settings.py`.

### Task 3: API
main: статус с требованиями, `/api/check-sub`, проверка в `/api/register`, подтверждение регистрации, запуск Notifier. admin: `/api/settings` GET/POST, `/api/matches/{id}/schedule|lobby|resend`, win с `technical`. `bracket.py`: поля `no`, `starts`, `technical`, `delivery`, `lobby` (только админ).

### Task 4: UI
index: шаги подписок, `requestWriteAccess`, время и ТП в сетке. admin: «Настройки», диалоги «Время»/«Лобби», «Тех. победа», статусы доставки. Скриншоты.

### Task 5: README, ревью, пуш.
