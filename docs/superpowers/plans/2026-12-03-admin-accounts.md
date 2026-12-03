# Admin Accounts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Персональные админ-аккаунты с ролью главного, скрытый адрес из `ADMIN_PATH`, необязательный вход с кодом из Telegram, журнал действий и аудит безопасности.

**Architecture:** Таблицы `admins`, `admin_codes`, `audit_log` в Neon; вся запись — через `SECURITY DEFINER`-функции, права главного проверяются в SQL. Хэши, коды, токены — stdlib-модуль `auth.py`. Админ-маршруты — `APIRouter` в `admin.py`, смонтированный под `ADMIN_PATH`; cookie с `path=ADMIN_PATH`.

**Tech Stack:** как раньше (FastAPI, psycopg 3, Postgres/Neon, vanilla JS); hashlib.scrypt.

**Spec:** `docs/superpowers/specs/2026-12-03-admin-accounts-design.md`

## Global Constraints
- `ADMIN_PATH` только из env; формат `^/[a-z0-9][a-z0-9_-]{2,40}$`; без него админка не регистрируется. Значение не пишется в код/README.
- Код: 18 символов из алфавита без `Il1O0o`, `&<>`, со спецсимволами `!#$%*+-=?@`; TTL 300 с; 5 попыток.
- Пароль 12..128 символов; логин `^[a-z0-9_.-]{3,32}$` (приводится к нижнему регистру).
- scrypt n=2**14, r=8, p=1, соль 16 байт.
- Сессия 12 ч; токен содержит admin_id и session_version; любая смена пароля/отключение/удаление/выход увеличивает версию.
- Ответ на неверный логин и на неверный пароль одинаковый: «Неверный логин или пароль».

## Review Focus
1. Обычный админ шлёт запрос управления админами напрямую в API → 403 (SQL EC020 + проверка в Python; SQL-тест).
2. Главный пытается отключить/удалить себя → отказ (SQL-тест EC021).
3. Ввод кода после 5 ошибок верным кодом → отказ, нужен новый вход (SQL-тест).
4. Старая cookie после смены пароля → 401 (тест `auth` на версию + SQL bump).
5. Перебор логинов: неизвестный логин отвечает так же и не быстрее (dummy-хэш; тест verify_password на DUMMY).

---

### Task 1: SQL — админы, коды, журнал
**Files:** Modify `schema.sql`; Test `tests/sql/test_admins.sql`; Modify `tests/run_sql_tests.sh` (гонять все `tests/sql/*.sql`).
**Produces (SQL):** `admins(id, login unique, pw_hash, is_owner, active, tg_chat_id, twofa, session_version, created_at)`; `admin_codes(admin_id pk, purpose, code_hash, chat_id, expires_at, attempts)`; `audit_log(id, at, actor text, action text, details text)`.
Функции (все `SECURITY DEFINER`, EXECUTE для `exotic_app`):
- `admin_bootstrap(p_login, p_hash, p_reset_2fa bool, p_reset_password bool) returns void` — создаёт главного, если его нет; флаги сбрасывают 2FA/пароль главного (+версия).
- `admin_by_login(p_login) returns setof admin_row` (с pw_hash), `admin_by_id(p_id)` (без хэша), `admin_list()` (без хэша).
- `admin_create(p_actor, p_login, p_hash) returns bigint` — EC020 не главный, EC022 логин занят.
- `admin_update(p_actor, p_id, p_login text, p_hash text, p_active bool, p_reset_2fa bool) returns void` — NULL = не менять; EC020/EC021 (себя отключать нельзя)/EC022/EC023 нет такого; версия +1 при пароле/отключении/сбросе.
- `admin_delete(p_actor, p_id) returns void` — EC020/EC021/EC023.
- `admin_set_password(p_id, p_hash)`, `admin_set_2fa(p_id, p_enabled, p_chat_id)`, `admin_logout(p_id)` — версия +1 (кроме 2fa).
- `code_issue(p_admin, p_purpose, p_hash, p_chat_id, p_ttl int)`, `code_check(p_admin, p_purpose, p_hash) returns bigint` (chat_id) — EC010 нет/истёк, EC011 неверный, EC012 попытки кончились (код удаляется); успех удаляет код.
- `audit_add(p_actor, p_action, p_details)`, `audit_list(p_limit int)`.
- [ ] Тесты: bootstrap идемпотентен; reset флаги; не-главный create → EC020; главный отключает себя → EC021; дубль логина в другом регистре → EC022; update пароля увеличивает версию; code: неверный ×4 → EC011, 5-й → EC012, затем верный → EC010; истёкший → EC010; верный → chat_id и повтор → EC010; `exotic_app` не может `SELECT pw_hash FROM admins`.
- [ ] RED → реализация → GREEN → commit.

### Task 2: auth.py
**Produces:** `hash_password(pw) -> str`, `verify_password(pw, stored) -> bool`, `DUMMY_HASH`, `validate_login(s) -> str`, `validate_password(s) -> str`, `gen_code(n=18) -> str`, `CODE_ALPHABET`, `code_digest(secret, code) -> str` (strip пробелов), `make_token(secret, kind, admin_id, version, ttl, now=None) -> str`, `read_token(secret, kind, token, now=None) -> tuple[int,int]|None`, `valid_admin_path(p) -> bool`.
- [ ] Тесты: hash/verify roundtrip, неверный пароль, мусорный stored → False; DUMMY_HASH проверяется; код 18 символов, только алфавит, нет `Il1O0o&<>`, есть разнообразие; digest игнорирует пробелы/переводы строк; токен: kind «login» не читается как «session», истёк, подделка; path: `/<секретный-адрес>` ок, `/admin/../x`, `/`, `panel`, `/a` — нет.
- [ ] Удалить из `security.py` `make_session/check_session/session_key` и их тесты.
- [ ] RED → GREEN → commit.

### Task 3: db.py + admin.py + main.py
**Files:** Modify `db.py` (обёртки к функциям Task 1, коды EC010–EC012 → 400/429, EC020 → 403, EC021/EC022 → 409, EC023 → 404); Create `admin.py`; Modify `main.py`, `notify.py` (`send_code(token, chat_id, code) -> bool`, HTML `<code>`), `render.yaml`, `.env.example`.
**Маршруты под `ADMIN_PATH`:** `GET ""` (страница), `POST /api/login {login,password}` → `{ok}` или `{need_code:true}` + cookie `ec_2fa` (5 мин); `POST /api/verify {code}`; `POST /api/logout`; `GET /api/me`; `POST /api/me/password {current,new}`; `POST /api/me/2fa/start {chat_id}`; `POST /api/me/2fa/confirm {code}`; `POST /api/me/2fa/disable {password}`; команды/лимит/CSV/resync как раньше; `GET|POST|PATCH|DELETE /api/admins…` (главный); `GET /api/audit` (главный). Мутирующие требуют `X-Requested-With: exotic`. Лимитер по IP и по логину.
- [ ] `py_compile`, pyright без новых ошибок, весь pytest зелёный; commit.

### Task 4: Страницы
**Files:** `pages/login.html` (шаг логина и шаг кода), `pages/admin.html` (вкладки Команды / Профиль / Админы / Журнал; последние две — только главному), `tests/ui_shots.py`.
- [ ] Скриншоты: вход, шаг кода, профиль с 2FA, вкладка админов; XSS-логин отображается текстом. Commit.

### Task 5: Документация и аудит
- [ ] README: новые переменные, роли, 2FA, аварийный сброс (без значения `ADMIN_PATH`).
- [ ] Ревью безопасности всего репозитория свежим проверяющим; исправления по TDD; push в `main`.
