#!/usr/bin/env bash
# Поднимает временный Postgres, применяет schema.sql дважды (проверка идемпотентности)
# и запускает tests/sql/test_schema.sql. Нужен Postgres 14+ (initdb, pg_ctl).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PGBIN="${PGBIN:-$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | sort -V | tail -1)}"
DIR="$(mktemp -d /tmp/ecpg.XXXX)"
PORT="${PGPORT_TEST:-54329}"
RUN=()
if [ "$(id -u)" = "0" ]; then chown postgres "$DIR"; RUN=(runuser -u postgres --); fi
cleanup() { "${RUN[@]}" "$PGBIN/pg_ctl" -D "$DIR/data" -m immediate stop >/dev/null 2>&1 || true; rm -rf "$DIR"; }
trap cleanup EXIT
"${RUN[@]}" "$PGBIN/initdb" -D "$DIR/data" -U postgres -A trust >/dev/null
"${RUN[@]}" "$PGBIN/pg_ctl" -D "$DIR/data" -o "-p $PORT -k $DIR -c listen_addresses=''" -l "$DIR/log" -w start >/dev/null
PSQL=("${RUN[@]}" "$PGBIN/psql" -h "$DIR" -p "$PORT" -U postgres -d postgres -v ON_ERROR_STOP=1 -q)
"${PSQL[@]}" < "$ROOT/schema.sql"
"${PSQL[@]}" < "$ROOT/schema.sql"
for t in "$ROOT"/tests/sql/test_*.sql; do echo "== $(basename "$t")"; "${PSQL[@]}" < "$t"; done
echo "SQL tests: OK"
