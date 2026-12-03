# Bracket and Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Закрытие регистрации, сетка на вылет (сборка/перемешивание/закрепление/победитель/отмена), просмотр сетки игроками, дашборд, редизайн формы и админки по референсам.

**Architecture:** Состояние и матчи в Neon, вся логика в `SECURITY DEFINER`-функциях; Python — тонкие обёртки и эндпоинты; публичная сетка кэшируется (TTLCache 15 с). Фронт — vanilla, сетка рисуется DOM-колонками раундов.

**Tech Stack:** как в проекте.

**Spec:** `docs/superpowers/specs/2026-12-03-bracket-and-redesign-design.md`

## Global Constraints
- Ошибки SQL: EC030 сетка закреплена, EC031 мало команд (<2), EC032 регистрация открыта (нельзя собрать), EC033 матч не готов / команда не в матче / уже есть победитель, EC034 отменить нельзя, EC035 регистрация закрыта (для `register_team`), EC036 сетки нет / не закреплена.
- `settings`: `registration_open` default `1`, `bracket_state` default `none`.
- Размер сетки: 2^ceil(log2(n)), n ≥ 2; не более одного пропуска в матче.
- Публичная сетка — только при `locked`, только названия команд.
- Герой: webp ≤ 150 КБ; логотип MLBB и чужие арты не используются.

## Review Focus
1. 3 команды → сетка на 4, один пропуск, пропустившая команда уже во 2-м раунде (SQL-тест).
2. Победитель в матче, где нет второй команды (ждёт соперника) → EC033 (SQL-тест).
3. Отмена победителя, когда следующий матч уже сыгран → EC034 (SQL-тест).
4. Удаление команды из закреплённой сетки → EC030; из черновика → черновик удалён (SQL-тест).
5. Открытие регистрации при черновике удаляет черновик; при закреплённой → EC030 (SQL-тест).

---

### Task 1: SQL — регистрация, сетка, статистика
**Files:** Modify `schema.sql`; Test `tests/sql/test_bracket.sql`.
**Produces:** `set_registration(p_open bool) returns text` (новое `bracket_state`); `bracket_build() returns void` (собирает/перемешивает, state=draft); `bracket_lock()`; `bracket_get() returns table(id, round, slot, team_a, team_a_name, team_b, team_b_name, winner)`; `bracket_state() returns text`; `match_win(p_match bigint, p_team bigint)`; `match_undo(p_match bigint)`; `registrations_by_day(p_days int) returns table(day text, n int)`; изменения: `register_team` (EC035), `delete_team` (EC030 при locked, черновик удаляется), `tournament_status()` + `registration_open bool, bracket_state text`.
- [ ] Тесты Review Focus 1–5 + 8 команд → 4/2/1 матчей; build при открытой регистрации → EC032; 1 команда → EC031; lock → build EC030; победитель продвигается в правильный слот; финал → чемпион (winner финала); register при закрытой → EC035; exotic_app не пишет в `matches`.
- [ ] RED → GREEN → commit.

### Task 2: db.py + admin API + публичный API
**Files:** Modify `db.py`, `admin.py`, `main.py`.
**Produces:** db: `set_registration(open) -> str`, `bracket_build()`, `bracket_lock()`, `bracket() -> dict{state, rounds:[[match]], champion}` (через чистую `shape_bracket(rows, state) -> dict` в `bracket.py`), `match_win(id, team)`, `match_undo(id)`, `registrations_by_day(days)`. Admin: `POST /api/registration {open}`, `POST /api/bracket/build`, `POST /api/bracket/lock`, `POST /api/matches/{id}/win {team_id}`, `POST /api/matches/{id}/undo`, `GET /api/bracket`, `GET /api/dashboard`. Public: `GET /api/bracket` (locked only, без id команд кроме для подсветки — поле `mine` по init_data не нужно: подсветка по названию на клиенте). Аудит каждого действия.
- [ ] Тесты `tests/test_bracket.py` для `shape_bracket`: раунды по порядку, названия, чемпион, пустая сетка, публичная версия без team id.
- [ ] py_compile + pyright; commit.

### Task 3: Ассеты и форма
**Files:** `static/hero.webp`, `static/index.html`, `static/theme.css`.
- [ ] Экран-приветствие по референсу 1 → форма; вкладка «Сетка»; состояния; скриншоты 390×844.

### Task 4: Админка
**Files:** `pages/admin.html`.
- [ ] Боковое меню, Главная (карточки, график SVG, последние заявки, быстрые действия), Сетка (сборка, перемешивание, закрепление, победитель, отмена); скриншоты 1280 и 390.

### Task 5: Документация, ревью, пуш
- [ ] README: закрытие регистрации, сетка, обновить `schema.sql` в Neon. Финальное ревью свежим проверяющим, исправления, push.
