"""봇 → 사이트(portfolio Next.js/Prisma) Postgres 연결.

환전(/환전)과 상점 역할 환불에서 사이트 포인트를 직접 증감하기 위해 사용한다.
사이트 DB URL은 환경변수 `SITE_DATABASE_URL` 로 주입한다.
Prisma 매핑: 모델 User→테이블 `users`(id, points), Account→`accounts`(provider, "providerAccountId", "userId").
컬럼이 camelCase 라 따옴표가 필요하다.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from uuid import uuid4

try:
    import psycopg2  # type: ignore
except Exception:  # noqa: BLE001 - optional dependency
    psycopg2 = None  # type: ignore

SITE_DB_CONNECT_TIMEOUT = int(os.environ.get("SITE_DB_CONNECT_TIMEOUT", "5"))


def _site_url() -> str | None:
    value = (os.environ.get("SITE_DATABASE_URL") or "").strip()
    return value or None


def site_db_available() -> bool:
    return _site_url() is not None and psycopg2 is not None


def _connect():
    url = _site_url()
    if not url or psycopg2 is None:
        return None
    try:
        return psycopg2.connect(
            url,
            connect_timeout=SITE_DB_CONNECT_TIMEOUT,
            application_name="discord_bot_site",
        )
    except Exception as e:  # noqa: BLE001
        print(f"[site-db] 연결 실패: {e}")
        return None


def get_site_user_id(discord_id: str) -> str | None:
    """디스코드 연동(Account provider='discord')된 사이트 유저 id를 반환. 없으면 None."""
    conn = _connect()
    if conn is None:
        return None
    try:
        cur = conn.cursor()
        cur.execute(
            'SELECT "userId" FROM accounts WHERE provider = %s AND "providerAccountId" = %s LIMIT 1',
            ("discord", str(discord_id)),
        )
        row = cur.fetchone()
        return str(row[0]) if row else None
    except Exception as e:  # noqa: BLE001
        print(f"[site-db] get_site_user_id 실패: {e}")
        return None
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def add_site_points(site_user_id: str, amount: int) -> bool:
    """사이트 유저 포인트를 amount 만큼 증가(음수면 차감). 성공 시 True."""
    conn = _connect()
    if conn is None:
        return False
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE users SET points = points + %s WHERE id = %s",
            (int(amount), str(site_user_id)),
        )
        ok = cur.rowcount == 1
        conn.commit()
        return ok
    except Exception as e:  # noqa: BLE001
        print(f"[site-db] add_site_points 실패: {e}")
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def add_site_badge(site_user_id: str, badge_key: str) -> bool:
    """사이트 user_badges 에 배지 부여(멱등). 메타데이터는 사이트 lib/badges.ts 에 있음."""
    conn = _connect()
    if conn is None:
        return False
    try:
        cur = conn.cursor()
        cur.execute(
            'INSERT INTO user_badges (id, "userId", "badgeKey", "earnedAt") '
            'VALUES (%s, %s, %s, %s) ON CONFLICT ("userId", "badgeKey") DO NOTHING',
            (
                "bot_" + uuid4().hex,
                str(site_user_id),
                str(badge_key),
                datetime.now(timezone.utc),
            ),
        )
        conn.commit()
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[site-db] add_site_badge 실패: {e}")
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
