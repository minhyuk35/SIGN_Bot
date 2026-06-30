import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Optional

try:
    import psycopg2  # type: ignore
except Exception:  # noqa: BLE001 - optional dependency
    psycopg2 = None  # type: ignore

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "database.db"
POSTGRES_CONNECT_TIMEOUT = int(os.environ.get("BOT_DB_CONNECT_TIMEOUT", "5"))
STRICT_POSTGRES = os.environ.get("BOT_DB_STRICT_POSTGRES", "false").lower() in {"1", "true", "yes", "on"}
_FORCE_SQLITE = False


def _get_postgres_url() -> Optional[str]:
    value = os.environ.get("BOT_DATABASE_URL") or os.environ.get("DATABASE_URL")
    value = (value or "").strip()
    if not value:
        return None

    # Common copy/paste mistakes we want to tolerate:
    # - Neon UI "psql 'postgresql://...'" snippet
    # - Nested assignment like "BOT_DATABASE_URL=postgresql://..."
    # - Values wrapped in quotes
    value = value.strip().strip('"').strip("'")
    lowered = value.lower()
    if lowered.startswith("psql"):
        for scheme in ("postgresql://", "postgres://", "pgsql://", "timescale://"):
            idx = lowered.find(scheme)
            if idx != -1:
                value = value[idx:]
                break

    for prefix in ("bot_database_url=", "database_url="):
        if value.lower().startswith(prefix):
            value = value.split("=", 1)[1].strip()
            break

    # If the scheme exists later in the string (e.g. "X=postgresql://..."), keep from the scheme.
    lowered = value.lower()
    for scheme in ("postgresql://", "postgres://", "pgsql://", "timescale://"):
        idx = lowered.find(scheme)
        if idx > 0:
            value = value[idx:]
            break

    value = value.strip().strip('"').strip("'")
    return value or None


def _get_sqlite_path() -> Path:
    path = Path(os.environ.get("BOT_DB_PATH", DEFAULT_DB_PATH))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


_UPSERT_REWRITES: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"insert\s+or\s+replace\s+into\s+points\b", re.IGNORECASE),
        """
        INSERT INTO points (guild_id, user_id, points)
        VALUES (?, ?, ?)
        ON CONFLICT (guild_id, user_id) DO UPDATE SET
            points = EXCLUDED.points
        """,
    ),
    (
        re.compile(r"insert\s+or\s+replace\s+into\s+rpoints\b", re.IGNORECASE),
        """
        INSERT INTO rpoints (guild_id, server_points)
        VALUES (?, ?)
        ON CONFLICT (guild_id) DO UPDATE SET
            server_points = EXCLUDED.server_points
        """,
    ),
    (
        re.compile(r"insert\s+or\s+replace\s+into\s+wallet\b", re.IGNORECASE),
        """
        INSERT INTO wallet (guild_id, user_id, coins, balance, purchase_history)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (guild_id, user_id) DO UPDATE SET
            coins = EXCLUDED.coins,
            balance = EXCLUDED.balance,
            purchase_history = EXCLUDED.purchase_history
        """,
    ),
    (
        re.compile(r"insert\s+or\s+replace\s+into\s+checklist\b", re.IGNORECASE),
        """
        INSERT INTO checklist (guild_id, user_id, last_check, streak, total)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (guild_id, user_id) DO UPDATE SET
            last_check = EXCLUDED.last_check,
            streak = EXCLUDED.streak,
            total = EXCLUDED.total
        """,
    ),
    (
        re.compile(r"insert\s+or\s+replace\s+into\s+level_role_config\b", re.IGNORECASE),
        """
        INSERT INTO level_role_config (guild_id, level, add_role_ids, remove_role_ids)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (guild_id, level) DO UPDATE SET
            add_role_ids = EXCLUDED.add_role_ids,
            remove_role_ids = EXCLUDED.remove_role_ids
        """,
    ),
    (
        re.compile(r"insert\s+or\s+replace\s+into\s+level_channel_config\b", re.IGNORECASE),
        """
        INSERT INTO level_channel_config (guild_id, key, value)
        VALUES (?, ?, ?)
        ON CONFLICT (guild_id, key) DO UPDATE SET
            value = EXCLUDED.value
        """,
    ),
    (
        re.compile(r"insert\s+or\s+replace\s+into\s+daily_quest_progress\b", re.IGNORECASE),
        """
        INSERT INTO daily_quest_progress (guild_id, user_id, quest_date, quest_id, completed)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (guild_id, user_id, quest_date, quest_id) DO UPDATE SET
            completed = EXCLUDED.completed
        """,
    ),
    (
        re.compile(r"insert\s+or\s+replace\s+into\s+quest_panel\b", re.IGNORECASE),
        """
        INSERT INTO quest_panel (guild_id, channel_id, message_id, quest_date)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (guild_id) DO UPDATE SET
            channel_id = EXCLUDED.channel_id,
            message_id = EXCLUDED.message_id,
            quest_date = EXCLUDED.quest_date
        """,
    ),
    (
        re.compile(r"insert\s+or\s+replace\s+into\s+daily_quest_streak\b", re.IGNORECASE),
        """
        INSERT INTO daily_quest_streak (guild_id, user_id, streak, last_complete_date)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (guild_id, user_id) DO UPDATE SET
            streak = EXCLUDED.streak,
            last_complete_date = EXCLUDED.last_complete_date
        """,
    ),
    (
        re.compile(r"insert\s+or\s+replace\s+into\s+timed_role_assignments\b", re.IGNORECASE),
        """
        INSERT INTO timed_role_assignments (guild_id, user_id, role_id, expires_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (guild_id, user_id, role_id) DO UPDATE SET
            expires_at = EXCLUDED.expires_at
        """,
    ),
    (
        re.compile(r"insert\s+or\s+ignore\s+into\s+game_settlements\b", re.IGNORECASE),
        """
        INSERT INTO game_settlements (settlement_id, created_at)
        VALUES (?, ?)
        ON CONFLICT (settlement_id) DO NOTHING
        """,
    ),
    (
        re.compile(r"insert\s+or\s+replace\s+into\s+user_jobs\b", re.IGNORECASE),
        """
        INSERT INTO user_jobs (guild_id, user_id, job_id, last_work_at, total_earned, work_count)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (guild_id, user_id) DO UPDATE SET
            job_id = EXCLUDED.job_id,
            last_work_at = EXCLUDED.last_work_at,
            total_earned = EXCLUDED.total_earned,
            work_count = EXCLUDED.work_count
        """,
    ),
]


def _rewrite_sql_for_postgres(sql: str) -> str:
    for pattern, replacement in _UPSERT_REWRITES:
        if pattern.search(sql):
            return replacement
    return sql


def _qmark_to_percent_s(sql: str) -> str:
    out: list[str] = []
    in_single = False
    in_double = False
    i = 0

    while i < len(sql):
        ch = sql[i]
        if ch == "'" and not in_double:
            if in_single and i + 1 < len(sql) and sql[i + 1] == "'":
                out.append("''")
                i += 2
                continue
            in_single = not in_single
            out.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            if in_double and i + 1 < len(sql) and sql[i + 1] == '"':
                out.append('""')
                i += 2
                continue
            in_double = not in_double
            out.append(ch)
            i += 1
            continue
        if ch == "?" and not in_single and not in_double:
            out.append("%s")
            i += 1
            continue
        out.append(ch)
        i += 1

    return "".join(out)


class _PostgresCursor:
    def __init__(self, cursor: Any):
        self._cursor = cursor

    def execute(self, sql: str, params: Optional[Iterable[Any]] = None):
        rewritten = _rewrite_sql_for_postgres(sql)
        rewritten = _qmark_to_percent_s(rewritten)
        if params is None:
            return self._cursor.execute(rewritten)
        return self._cursor.execute(rewritten, params)

    def executemany(self, sql: str, seq_of_params: Iterable[Iterable[Any]]):
        rewritten = _rewrite_sql_for_postgres(sql)
        rewritten = _qmark_to_percent_s(rewritten)
        return self._cursor.executemany(rewritten, seq_of_params)

    def __getattr__(self, name: str):
        return getattr(self._cursor, name)


class _PostgresConnection:
    def __init__(self, conn: Any):
        self._conn = conn

    def cursor(self, *args: Any, **kwargs: Any):
        return _PostgresCursor(self._conn.cursor(*args, **kwargs))

    def __enter__(self):
        # Behave like a normal DB-API connection in a context manager.
        return self

    def __exit__(self, exc_type, exc, tb):
        # psycopg2 commits on successful exit and rolls back on exception.
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            self._conn.close()
        return False

    def __getattr__(self, name: str):
        return getattr(self._conn, name)


def get_db_connection():
    """
    Returns a DB connection for the bot.

    - If `BOT_DATABASE_URL` is set (recommended), uses Postgres (Neon).
    - Else if `DATABASE_URL` is set, uses that as a fallback.
    - Else falls back to local SQLite at `BOT_DB_PATH` (or `data/database.db`).

    The rest of the bot code uses SQLite-style `?` placeholders; for Postgres we
    adapt them to `%s` transparently via a lightweight cursor wrapper.
    """
    global _FORCE_SQLITE
    postgres_url = None if _FORCE_SQLITE else _get_postgres_url()
    if postgres_url:
        if psycopg2 is None:
            raise RuntimeError(
                "BOT_DATABASE_URL is set but psycopg2 is not installed. "
                "Install it with: pip install psycopg2-binary"
            )
        try:
            raw_conn = psycopg2.connect(
                postgres_url,
                connect_timeout=POSTGRES_CONNECT_TIMEOUT,
                application_name="discord_bot",
            )
            return _PostgresConnection(raw_conn)
        except Exception as e:  # noqa: BLE001 - Neon can be unavailable during local bot startup
            if STRICT_POSTGRES:
                raise
            _FORCE_SQLITE = True
            print(f"[bot-db] Postgres connection failed, falling back to SQLite: {e}")

    sqlite_path = _get_sqlite_path()
    return sqlite3.connect(str(sqlite_path), timeout=5)


def _apply_schema(cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS points (
            guild_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            points INTEGER DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS checklist (
            guild_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            last_check TEXT,
            streak INTEGER DEFAULT 0,
            total INTEGER DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpoints (
            guild_id TEXT NOT NULL,
            server_points INTEGER DEFAULT 1000,
            PRIMARY KEY (guild_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS levels (
            user_id TEXT PRIMARY KEY,
            guild_id TEXT NOT NULL,
            time INTEGER DEFAULT 0,
            level INTEGER DEFAULT 1
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS wallet (
            guild_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            coins TEXT DEFAULT '{}',
            balance INTEGER DEFAULT 0,
            purchase_history TEXT DEFAULT '{}',
            PRIMARY KEY (guild_id, user_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS cooldowns (
            guild_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            command_name TEXT NOT NULL,
            next_allowed_date DATE DEFAULT NULL,
            PRIMARY KEY (guild_id, user_id, command_name)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS guild_point_shop_items (
            guild_id TEXT NOT NULL,
            item_order INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            role_name TEXT NOT NULL,
            role_id TEXT,
            price INTEGER NOT NULL DEFAULT 0,
            description TEXT NOT NULL DEFAULT '',
            updated_at TEXT,
            PRIMARY KEY (guild_id, item_order)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS guild_event_logs (
            event_id TEXT NOT NULL,
            guild_id TEXT NOT NULL,
            event_key TEXT NOT NULL,
            summary TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            actor_user_id TEXT,
            target_user_id TEXT,
            channel_id TEXT,
            created_at TEXT NOT NULL,
            PRIMARY KEY (event_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_guild_event_logs_guild_created_at
        ON guild_event_logs (guild_id, created_at DESC)
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS level_role_config (
            guild_id TEXT NOT NULL,
            level INTEGER NOT NULL,
            add_role_ids TEXT NOT NULL DEFAULT '[]',
            remove_role_ids TEXT NOT NULL DEFAULT '[]',
            PRIMARY KEY (guild_id, level)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS level_channel_config (
            guild_id TEXT NOT NULL,
            key TEXT NOT NULL,
            value TEXT NOT NULL,
            PRIMARY KEY (guild_id, key)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS daily_quest_progress (
            guild_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            quest_date TEXT NOT NULL,
            quest_id INTEGER NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, user_id, quest_date, quest_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS quest_panel (
            guild_id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            message_id TEXT NOT NULL,
            quest_date TEXT NOT NULL
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS daily_quest_streak (
            guild_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            last_complete_date TEXT,
            streak INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS daily_voice_time (
            guild_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            date TEXT NOT NULL,
            seconds INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, user_id, date)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS timed_role_assignments (
            guild_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            role_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            PRIMARY KEY (guild_id, user_id, role_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS game_settlements (
            settlement_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );
        """
    )
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_game_settlements_created_at
        ON game_settlements (created_at)
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS shop_role_grants (
            grant_id        TEXT PRIMARY KEY,
            guild_id        TEXT NOT NULL,
            discord_user_id TEXT NOT NULL,
            role_id         TEXT NOT NULL,
            site_user_id    TEXT NOT NULL DEFAULT '',
            refund_points   INTEGER NOT NULL DEFAULT 0,
            status          TEXT NOT NULL DEFAULT 'pending',
            created_at      TEXT NOT NULL,
            processed_at    TEXT
        );
        """
    )
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_shop_role_grants_status
        ON shop_role_grants (status)
        """
    )
    # ─── 통합 생태계 (Phase 1: 채집) ───────────────────────────────
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS eco_dex (
            guild_id        TEXT NOT NULL,
            user_id         TEXT NOT NULL,
            creature_id     TEXT NOT NULL,
            count           INTEGER NOT NULL DEFAULT 0,
            first_caught_at TEXT,
            PRIMARY KEY (guild_id, user_id, creature_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS eco_inventory (
            guild_id TEXT NOT NULL,
            user_id  TEXT NOT NULL,
            item_key TEXT NOT NULL,
            qty      INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, user_id, item_key)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS eco_voice (
            guild_id      TEXT NOT NULL,
            user_id       TEXT NOT NULL,
            total_seconds INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS eco_farm_plots (
            guild_id     TEXT NOT NULL,
            user_id      TEXT NOT NULL,
            plot_index   INTEGER NOT NULL,
            seed_key     TEXT,
            plant_voice  INTEGER NOT NULL DEFAULT 0,
            planted_at   TEXT,
            PRIMARY KEY (guild_id, user_id, plot_index)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS eco_skills (
            guild_id  TEXT NOT NULL,
            user_id   TEXT NOT NULL,
            skill_key TEXT NOT NULL,
            level     INTEGER NOT NULL DEFAULT 1,
            exp       INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, user_id, skill_key)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS eco_pets (
            pet_id    TEXT PRIMARY KEY,
            guild_id  TEXT NOT NULL,
            user_id   TEXT NOT NULL,
            species   TEXT NOT NULL,
            nickname  TEXT,
            level     INTEGER NOT NULL DEFAULT 1,
            exp       INTEGER NOT NULL DEFAULT 0,
            intimacy  INTEGER NOT NULL DEFAULT 0,
            active    INTEGER NOT NULL DEFAULT 0,
            created_at TEXT
        );
        """
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_eco_pets_owner ON eco_pets (guild_id, user_id)"
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS eco_market (
            listing_id TEXT PRIMARY KEY,
            guild_id   TEXT NOT NULL,
            seller_id  TEXT NOT NULL,
            item_key   TEXT NOT NULL,
            qty        INTEGER NOT NULL,
            price      INTEGER NOT NULL,
            status     TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL
        );
        """
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_eco_market_open ON eco_market (guild_id, status)"
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS eco_cooldowns (
            guild_id TEXT NOT NULL,
            user_id  TEXT NOT NULL,
            action   TEXT NOT NULL,
            day      TEXT NOT NULL,
            count    INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, user_id, action, day)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS eco_season (
            guild_id  TEXT NOT NULL,
            user_id   TEXT NOT NULL,
            season_id TEXT NOT NULL,
            score     INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, user_id, season_id)
        );
        """
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_eco_season_board ON eco_season (guild_id, season_id, score)"
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS user_jobs (
            guild_id      TEXT NOT NULL,
            user_id       TEXT NOT NULL,
            job_id        TEXT NOT NULL,
            last_work_at  TEXT,
            total_earned  INTEGER NOT NULL DEFAULT 0,
            work_count    INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """
    )
    # ─── 쿨타임 종료 DM 알림 예약 ─────────────────────────────────────
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS cooldown_notifications (
            user_id TEXT NOT NULL,
            cd_key  TEXT NOT NULL,
            label   TEXT NOT NULL,
            fire_at TEXT NOT NULL,
            PRIMARY KEY (user_id, cd_key)
        );
        """
    )
    # ─── 개인 리마인더 ────────────────────────────────────────────────
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS reminders (
            reminder_id TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL,
            message     TEXT NOT NULL,
            fire_at     TEXT NOT NULL,
            created_at  TEXT NOT NULL
        );
        """
    )
    # ─── 은행 / 이자 ──────────────────────────────────────────────────
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS bank_accounts (
            guild_id        TEXT NOT NULL,
            user_id         TEXT NOT NULL,
            balance         INTEGER NOT NULL DEFAULT 0,
            last_accrued_at TEXT,
            PRIMARY KEY (guild_id, user_id)
        );
        """
    )
    # ─── 주간 복권 ────────────────────────────────────────────────────
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS lottery_tickets (
            guild_id TEXT NOT NULL,
            round_id TEXT NOT NULL,
            user_id  TEXT NOT NULL,
            tickets  INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, round_id, user_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS lottery_pool (
            guild_id TEXT NOT NULL,
            round_id TEXT NOT NULL,
            pool     INTEGER NOT NULL DEFAULT 0,
            settled  INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, round_id)
        );
        """
    )
    # ─── 협동 보스 레이드 ─────────────────────────────────────────────
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS raid_session (
            guild_id   TEXT PRIMARY KEY,
            boss_key   TEXT NOT NULL,
            hp_max     INTEGER NOT NULL,
            hp_cur     INTEGER NOT NULL,
            status     TEXT NOT NULL DEFAULT 'active',
            message_id TEXT,
            channel_id TEXT,
            created_at TEXT,
            expires_at TEXT
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS raid_damage (
            guild_id TEXT NOT NULL,
            user_id  TEXT NOT NULL,
            damage   INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """
    )


def create_tables() -> None:
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        _apply_schema(cursor)
        conn.commit()
    except Exception as e:  # noqa: BLE001 - DB backend may vary
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001 - best-effort rollback
            pass
        print(f"[bot-db] create_tables failed: {e}")
    finally:
        conn.close()

    # NeonDB가 primary일 때 SQLite에도 스키마를 생성해둬서
    # NeonDB가 일시적으로 실패해 _FORCE_SQLITE=True로 폴백해도 테이블이 없는 오류가 나지 않게 함
    if _get_postgres_url():
        try:
            sqlite_path = _get_sqlite_path()
            sqlite_conn = sqlite3.connect(str(sqlite_path), timeout=5)
            _apply_schema(sqlite_conn.cursor())
            sqlite_conn.commit()
            sqlite_conn.close()
        except Exception as e:  # noqa: BLE001
            print(f"[bot-db] SQLite fallback schema init failed: {e}")


create_tables()
