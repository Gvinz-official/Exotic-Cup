# Exotic Cup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Перевести регистрацию Exotic Cup с `teams.json` на Neon Postgres, оформить Google Таблицу-копию, добавить админку (лимит, удаление), деплой на Render с самопингом и новый дизайн в стиле MLBB.

**Architecture:** FastAPI-приложение. Вся логика регистрации/удаления/лимита — в функциях Postgres (`SECURITY DEFINER`), приложение ходит под ролью `exotic_app`, которой разрешены только `EXECUTE` этих функций и `SELECT` на `teams`. Чистая логика (подпись Telegram, сессии, проверка состава) — в stdlib-модулях с тестами. Фронт — статичные HTML без сборки.

**Tech Stack:** Python 3.12, FastAPI, psycopg 3 (без пула: соединение на запрос, чтобы Neon засыпал), gspread, Postgres 16 / Neon, vanilla HTML/CSS/JS, Docker, Render.

**Spec:** `docs/superpowers/specs/2026-12-03-exotic-cup-design.md`

## Global Constraints
- Название: «Exotic Cup». Без логотипов/артов/шрифтов Moonton.
- `.env`, `service_account.json`, `teams.json`, `__pycache__` в `.gitignore`.
- `/health` не обращается к БД и Google.
- Соединение с БД: `DATABASE_URL` с `sslmode=require`; только параметризованные запросы.
- Сбой Google не меняет ответ API.
- Время в UI и таблице — `Asia/Tashkent`, формат `ДД.ММ.ГГГГ ЧЧ:ММ`.
- Самопинг: каждые 600 с на `${RENDER_EXTERNAL_URL}/health`, только если переменная задана.
- Env: `BOT_TOKEN`, `DATABASE_URL`, `SHEET_ID`, `GOOGLE_CREDS_FILE` или `GOOGLE_CREDS_JSON`, `ADMIN_PASSWORD`, `SESSION_SECRET`, `ADMIN_CHAT_ID` (опц.), `WEBAPP_URL` (для setup_bot).

## Review Focus
1. Две заявки одновременно на последнее место → ровно одна проходит (advisory lock в `register_team`; SQL-тест последовательных вызовов при лимите).
2. Название команды отличается только регистром/пробелами по краям → отказ «уже есть» (SQL-тест).
3. Лимит снижен ниже текущего числа → никто не удалён, новые заявки отклоняются (SQL-тест).
4. Неверный пароль много раз подряд → блокировка 15 мин после 5 ошибок (тест `security`).
5. Ник с `<script>` → хранится как есть, в админке экранируется (рендер через `textContent`; проверка в скриншот-тесте).

---

### Task 1: Схема БД и функции

**Files:**
- Create: `schema.sql`, `tests/sql/test_schema.sql`, `tests/run_sql_tests.sh`

**Interfaces:**
- Produces (SQL):
  - table `teams(id bigserial pk, created_at timestamptz default now(), team_name text, captain text, contact text, players jsonb, tg_id bigint unique, tg_username text)`, unique index on `lower(btrim(team_name))`.
  - table `settings(key text pk, value text)`, seed `max_teams=32`.
  - `register_team(p_team text, p_captain text, p_contact text, p_players jsonb, p_tg_id bigint, p_tg_username text) returns table(place int, total int, max_teams int)`; ошибки: `RAISE ... USING ERRCODE` `'EC001'` мест нет, `'EC002'` название занято, `'EC003'` этот Telegram уже зарегистрировал.
  - `delete_team(p_id bigint) returns bigint` (tg_id удалённой или NULL).
  - `set_max_teams(p_n int) returns int` (1..1000, иначе `'EC004'`).
  - `tournament_status() returns table(taken int, max_teams int)`.
  - Роль: блок в конце `schema.sql` создаёт `exotic_app` (NOLOGIN placeholder; пароль задаётся в README), `GRANT SELECT ON teams`, `GRANT EXECUTE` на 4 функции, `REVOKE ALL ON SCHEMA public FROM PUBLIC`-совместимо с Neon.

- [ ] Step 1: Написать `tests/sql/test_schema.sql` (DO-блоки с `ASSERT`): регистрация → place 1; повтор названия `' ALPHA '` vs `'alpha'` → EC002; повтор tg_id → EC003; `set_max_teams(1)` при 1 команде → следующая EC001; удаление → `tournament_status().taken` уменьшается, места пересчитываются; `set_max_teams(0)` → EC004; роль `exotic_app` не может `INSERT INTO teams`.
- [ ] Step 2: `tests/run_sql_tests.sh` — поднимает временный кластер `initdb` в `/tmp`, применяет `schema.sql`, гоняет тесты с `ON_ERROR_STOP=1`. Запустить → FAIL (нет schema.sql).
- [ ] Step 3: Написать `schema.sql` (идемпотентно: `IF NOT EXISTS`, `CREATE OR REPLACE`), функции `SECURITY DEFINER SET search_path = public, pg_temp`, `pg_advisory_xact_lock(4242)` в register/set/delete.
- [ ] Step 4: Запустить → все ASSERT проходят.
- [ ] Step 5: Commit `feat(db): Neon schema with locked registration functions`.

### Task 2: Чистая логика (stdlib)

**Files:**
- Create: `security.py`, `roster.py`, `tests/test_security.py`, `tests/test_roster.py`

**Interfaces:**
- `security.verify_init_data(init_data: str, bot_token: str, max_age: int = 86400, now: float | None = None) -> dict` — user dict; `ValueError` с русским текстом при ошибке.
- `security.make_session(secret: str, ttl: int = 43200, now=None) -> str`, `security.check_session(token: str, secret: str, now=None) -> bool`.
- `security.LoginLimiter(max_fails=5, window=900)` с `.blocked(ip, now=None) -> bool`, `.fail(ip, now=None)`, `.reset(ip)`.
- `roster.LANES = [("exp","Опыт"),("jungle","Лес"),("mid","Мид"),("gold","Золото"),("roam","Роум")]`
- `roster.validate_roster(data: dict) -> dict` — вход `{"main":[{"nick","game_id","server"}×5], "subs":[…0..2]}`; nick 2..24 после strip, game_id `^\d{5,12}$`, server `^\d{1,6}$`; возвращает нормализованное с `lane` у main; `ValueError` при ошибке.
- `roster.format_player(p: dict) -> str` → `"Nick · 123456789 (1234)"`.

- [ ] Step 1: Тесты: подписанный initData проходит; изменённый hash → ValueError; старый auth_date → ValueError «устарела»; сессия истекает по ttl и ломается при подмене; 5 ошибок → blocked, через 901 с — нет; roster: 4 основных → ошибка, 3 запасных → ошибка, `game_id="12ab5"` → ошибка, нормализация пробелов, lane по порядку.
- [ ] Step 2: `python3 -m pytest tests -q` → FAIL.
- [ ] Step 3: Реализовать модули.
- [ ] Step 4: Тесты → PASS.
- [ ] Step 5: Commit `feat: telegram auth, admin sessions, roster validation`.

### Task 3: Google Таблица

**Files:** Create `sheets.py`

**Interfaces:**
- `class Sheets(creds_file: str | None, creds_json: str | None, sheet_id: str | None)`; если не настроено — все методы no-op.
- `HEADERS = ["№","Дата","Команда","Капитан","Контакт","Опыт","Лес","Мид","Золото","Роум","Запасной 1","Запасной 2","Telegram ID","Username"]`
- `.append(row_team: dict)`, `.resync(teams: list[dict])` (clear + переписать + оформить), `.style()`: шапка `#0B1430` фон, `#F5C451` жирный текст, freeze 1 строка, ширины колонок, перенос, чередование `#F7F3E6`/белый через banding, границы.
- `team_to_row(team: dict) -> list[str]` — чистая функция (тест в `tests/test_roster.py`).
- Все методы ловят исключения и пишут в лог.

- [ ] Step 1: Тест `team_to_row` (порядок колонок, пустые запасные → ""). FAIL → реализовать → PASS.
- [ ] Step 2: Commit `feat: styled Google Sheets mirror`.

### Task 4: API и приложение

**Files:** Create `db.py`, `keepalive.py`; Rewrite `main.py`; Modify `requirements.txt` (`fastapi`, `uvicorn[standard]`, `psycopg[binary]`, `gspread`, `python-dotenv`), `setup_bot.py` (текст кнопки), `Dockerfile`.

**Interfaces:**
- `db.py`: `register(...) -> dict(place,total,max_teams)`, `status() -> dict(taken,max_teams)`, `team_by_tg(tg_id) -> dict|None`, `list_teams() -> list[dict]` (с `place`, `created` строкой по Ташкенту), `delete(id) -> int|None`, `set_max(n) -> int`. `class DbError(code, message)` из EC00x.
- Маршруты: `GET /` index; `GET /health`; `POST /api/status {init_data}` → `{taken,max_teams,open,my_team}`; `POST /api/register`; `GET /admin` (login или панель по cookie); `POST /admin/login` (form) → cookie `ec_admin` HttpOnly, Secure, SameSite=Strict; `POST /admin/logout`; `GET /api/admin/teams`; `POST /api/admin/limit {max_teams}`; `DELETE /api/admin/teams/{id}`; `POST /api/admin/resync`; `GET /api/admin/export.csv` (UTF-8 BOM).
- Lifespan стартует `keepalive.run(url)`.

- [ ] Step 1: `python3 -m py_compile *.py`; локальный прогон невозможен без fastapi/psycopg в среде — проверка импорта откладывается на CI/деплой (отметить в отчёте).
- [ ] Step 2: Commit `feat: Neon-backed API, admin endpoints, keepalive`.

### Task 5: Фронт (MLBB-стиль)

**Files:** Rewrite `static/index.html`; Create `static/admin.html`, `static/login.html`, `static/emblem.svg`.

- Index: эмблема, счётчик мест, блок «Команда», 5 слотов по линиям с иконками своей отрисовки, запасные, кнопка «В БОЙ», экран «ПОБЕДА» с местом, состояние «Регистрация закрыта» и «Ваша команда уже в сетке».
- Admin: счётчик, поле лимита, поиск, карточки команд, удаление с подтверждением, CSV, синхронизация таблицы. Весь пользовательский текст — `textContent`.
- [ ] Step 1: Скриншоты Playwright (мобильный 390×844) index с мок-`fetch`, экран «ПОБЕДА», admin с ником `<script>alert(1)</script>` → текст виден буквально.
- [ ] Step 2: Commit `feat(ui): MLBB-style registration and admin`.

### Task 6: Деплой и документация

**Files:** Create `render.yaml`, `.gitignore`, `.env.example`, `.dockerignore`; Rewrite `README.md`.
- README: Neon (проект, `schema.sql` в SQL Editor, пароль роли `exotic_app`, строка подключения с `-pooler`), Google, Render (Blueprint, env, secret file), бот, cron-job.org, безопасность (ротация токенов).
- [ ] Step 1: Проверить `git status` — секретов нет.
- [ ] Step 2: Commit + push в `main`.
