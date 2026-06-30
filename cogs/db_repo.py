from __future__ import annotations

import ast
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from .database import get_db_connection

POINT_SHOP_EMBED_KEYS: tuple[str, ...] = (
    "point_shop_embed_title",
    "point_shop_embed_description",
    "point_shop_embed_color",
    "point_shop_embed_thumbnail_url",
    "point_shop_embed_image_url",
    "point_shop_embed_footer",
)

POINT_SHOP_EMBED_DEFAULTS: dict[str, str] = {
    "point_shop_embed_title": "포인트 상점",
    "point_shop_embed_description": "번호를 보고 `상점구매 <번호>`로 구매하세요.",
    "point_shop_embed_color": "#5865F2",
    "point_shop_embed_thumbnail_url": "",
    "point_shop_embed_image_url": "",
    "point_shop_embed_footer": "SIGN Point Shop",
}


def _safe_parse_mapping(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = ast.literal_eval(value)
            if isinstance(parsed, dict):
                return parsed
        except (SyntaxError, ValueError):
            return {}
    return {}


def load_points_map() -> dict[str, dict[str, int]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT guild_id, user_id, points FROM points")
    rows = cursor.fetchall()
    conn.close()

    data: dict[str, dict[str, int]] = {}
    for guild_id, user_id, points in rows:
        data.setdefault(str(guild_id), {})[str(user_id)] = int(points or 0)
    return data


def save_points_map(points_map: dict[str, dict[str, int]]) -> None:
    conn = get_db_connection()
    cursor = conn.cursor()
    for guild_id, users in points_map.items():
        for user_id, points in users.items():
            cursor.execute(
                """
                INSERT OR REPLACE INTO points (guild_id, user_id, points)
                VALUES (?, ?, ?)
                """,
                (str(guild_id), str(user_id), int(points)),
            )
    conn.commit()
    conn.close()


def load_levels_map() -> dict[str, dict[str, tuple[int, int]]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT guild_id, user_id, time, level FROM levels")
    rows = cursor.fetchall()
    conn.close()

    data: dict[str, dict[str, tuple[int, int]]] = {}
    for guild_id, user_id, time_spent, level in rows:
        data.setdefault(str(guild_id), {})[str(user_id)] = (
            int(time_spent or 0),
            int(level or 1),
        )
    return data


def load_wallet_balances_map() -> dict[str, dict[str, int]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT guild_id, user_id, balance FROM wallet")
    rows = cursor.fetchall()
    conn.close()

    data: dict[str, dict[str, int]] = {}
    for guild_id, user_id, balance in rows:
        data.setdefault(str(guild_id), {})[str(user_id)] = int(balance or 0)
    return data


def load_wallets_map() -> dict[str, dict[str, dict[str, Any]]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT guild_id, user_id, coins, balance, purchase_history FROM wallet")
    rows = cursor.fetchall()
    conn.close()

    data: dict[str, dict[str, dict[str, Any]]] = {}
    for guild_id, user_id, coins, balance, purchase_history in rows:
        data.setdefault(str(guild_id), {})[str(user_id)] = {
            "coins": _safe_parse_mapping(coins),
            "balance": int(balance or 0),
            "purchase_history": _safe_parse_mapping(purchase_history),
        }
    return data


def save_wallets_map(wallets_map: dict[str, dict[str, dict[str, Any]]]) -> None:
    conn = get_db_connection()
    cursor = conn.cursor()
    for guild_id, users in wallets_map.items():
        for user_id, wallet in users.items():
            coins = str(wallet.get("coins", {}))
            balance = int(wallet.get("balance", 0))
            purchase_history = str(wallet.get("purchase_history", {}))
            cursor.execute(
                """
                INSERT OR REPLACE INTO wallet (guild_id, user_id, coins, balance, purchase_history)
                VALUES (?, ?, ?, ?, ?)
                """,
                (str(guild_id), str(user_id), coins, balance, purchase_history),
            )
    conn.commit()
    conn.close()


def get_guild_plan(guild_id: int | str) -> str:
    return "enterprise"


def is_plan_exempt_guild(guild_id: int | str) -> bool:
    return True


def set_guild_plan(guild_id: int | str, plan_name: str) -> None:
    return None


def get_feature_enabled(guild_id: int | str, feature_key: str) -> bool:
    return True


def set_feature_enabled(guild_id: int | str, feature_key: str, enabled: bool) -> None:
    return None


def get_level_role_map(guild_id: int | str) -> dict[int, str]:
    return {}


def get_level_role_records(guild_id: int | str) -> dict[int, dict[str, str]]:
    return {}


def set_level_role_name(guild_id: int | str, level: int, role_name: str) -> None:
    return None


def set_level_role_binding(guild_id: int | str, level: int, role_name: str, role_id: int | str | None) -> None:
    return None


def delete_level_role_name(guild_id: int | str, level: int) -> None:
    return None


def get_runtime_setting(guild_id: int | str, setting_key: str, default: str | None = None) -> str | None:
    return default


def set_runtime_setting(guild_id: int | str, setting_key: str, setting_value: str) -> None:
    return None


def delete_runtime_setting(guild_id: int | str, setting_key: str) -> None:
    return None


def get_runtime_settings(guild_id: int | str) -> dict[str, str]:
    return {}


def get_point_shop_embed_settings(guild_id: int | str) -> dict[str, str]:
    runtime_values = get_runtime_settings(guild_id)
    return {
        key: str(runtime_values.get(key, POINT_SHOP_EMBED_DEFAULTS[key]))
        for key in POINT_SHOP_EMBED_KEYS
    }


def save_point_shop_embed_settings(guild_id: int | str, values: dict[str, str]) -> None:
    for key in POINT_SHOP_EMBED_KEYS:
        raw = str(values.get(key, "") or "").strip()
        value = raw if raw else POINT_SHOP_EMBED_DEFAULTS.get(key, "")
        set_runtime_setting(guild_id, key, value)


def get_point_shop_items(guild_id: int | str) -> list[dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT item_order, item_name, role_name, role_id, price, description
        FROM guild_point_shop_items
        WHERE guild_id = ?
        ORDER BY item_order ASC
        """,
        (str(guild_id),),
    )
    rows = cursor.fetchall()
    conn.close()

    items: list[dict[str, Any]] = []
    for item_order, item_name, role_name, role_id, price, description in rows:
        try:
            order_no = int(item_order)
            parsed_price = int(price or 0)
        except (TypeError, ValueError):
            continue
        items.append(
            {
                "item_order": order_no,
                "item_name": str(item_name or "").strip(),
                "role_name": str(role_name or "").strip(),
                "role_id": str(role_id or "").strip(),
                "price": parsed_price,
                "description": str(description or "").strip(),
            }
        )
    return items


def append_point_shop_item(
    guild_id: int | str,
    item_name: str,
    role_name: str,
    role_id: int | str | None,
    price: int,
    description: str,
) -> int:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT COALESCE(MAX(item_order), 0) FROM guild_point_shop_items WHERE guild_id = ?",
        (str(guild_id),),
    )
    row = cursor.fetchone()
    next_order = int(row[0] or 0) + 1
    now = datetime.utcnow().isoformat(timespec="seconds")
    cursor.execute(
        """
        INSERT INTO guild_point_shop_items (
            guild_id, item_order, item_name, role_name, role_id, price, description, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(guild_id),
            next_order,
            str(item_name).strip(),
            str(role_name).strip(),
            str(role_id or "").strip(),
            int(price),
            str(description).strip(),
            now,
        ),
    )
    conn.commit()
    conn.close()
    return next_order


def delete_point_shop_item(guild_id: int | str, item_order: int) -> bool:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        DELETE FROM guild_point_shop_items
        WHERE guild_id = ? AND item_order = ?
        """,
        (str(guild_id), int(item_order)),
    )
    deleted = cursor.rowcount > 0
    if deleted:
        cursor.execute(
            """
            SELECT item_name, role_name, role_id, price, description
            FROM guild_point_shop_items
            WHERE guild_id = ?
            ORDER BY item_order ASC
            """,
            (str(guild_id),),
        )
        rows = cursor.fetchall()
        cursor.execute("DELETE FROM guild_point_shop_items WHERE guild_id = ?", (str(guild_id),))
        now = datetime.utcnow().isoformat(timespec="seconds")
        for idx, row in enumerate(rows, start=1):
            cursor.execute(
                """
                INSERT INTO guild_point_shop_items (
                    guild_id, item_order, item_name, role_name, role_id, price, description, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(guild_id),
                    idx,
                    str(row[0] or "").strip(),
                    str(row[1] or "").strip(),
                    str(row[2] or "").strip(),
                    int(row[3] or 0),
                    str(row[4] or "").strip(),
                    now,
                ),
            )
    conn.commit()
    conn.close()
    return deleted


def get_user_points(guild_id: str, user_id: str) -> int:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT points FROM points WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
    row = cursor.fetchone()
    conn.close()
    return int(row[0]) if row else 0


def add_user_points(guild_id: str, user_id: str, amount: int) -> int:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT points FROM points WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
    row = cursor.fetchone()
    current = int(row[0]) if row else 0
    new_total = max(0, current + amount)
    cursor.execute(
        "INSERT OR REPLACE INTO points (guild_id, user_id, points) VALUES (?, ?, ?)",
        (guild_id, user_id, new_total),
    )
    conn.commit()
    conn.close()
    return new_total


def credit_points_once(guild_id: str, user_id: str, amount: int, settlement_id: str) -> bool:
    """포인트를 '정확히 한 번만' 지급한다(중복 지급 방지).

    settlement_id를 game_settlements에 원자적으로 기록(claim)하고, 새로 기록된 경우에만
    포인트를 더한다. 이미 기록돼 있으면(다른 봇 인스턴스/재시도/버튼 연타) 아무 것도 하지
    않고 False를 반환한다. claim과 지급을 같은 트랜잭션에서 처리해, 둘 사이에서 프로세스가
    죽어도 '기록만 되고 지급은 안 된' 상태가 생기지 않게 한다.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT OR IGNORE INTO game_settlements (settlement_id, created_at) VALUES (?, ?)",
            (settlement_id, datetime.utcnow().isoformat(timespec="seconds")),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return False  # 이미 정산된 게임 → 중복 지급 차단

        cursor.execute(
            "SELECT points FROM points WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )
        row = cursor.fetchone()
        current = int(row[0]) if row else 0
        new_total = max(0, current + amount)
        cursor.execute(
            "INSERT OR REPLACE INTO points (guild_id, user_id, points) VALUES (?, ?, ?)",
            (guild_id, user_id, new_total),
        )

        # 중복 판정 창은 길어야 게임 수명(~2분)이므로 오래된 기록은 정리해 테이블을 작게 유지한다.
        cutoff = (datetime.utcnow() - timedelta(days=2)).isoformat(timespec="seconds")
        cursor.execute("DELETE FROM game_settlements WHERE created_at < ?", (cutoff,))

        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def deduct_user_points(guild_id: str, user_id: str, amount: int) -> tuple[bool, int]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT points FROM points WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
    row = cursor.fetchone()
    current = int(row[0]) if row else 0
    if current < amount:
        conn.close()
        return False, current
    new_total = current - amount
    cursor.execute(
        "INSERT OR REPLACE INTO points (guild_id, user_id, points) VALUES (?, ?, ?)",
        (guild_id, user_id, new_total),
    )
    conn.commit()
    conn.close()
    return True, new_total


def append_guild_event_log(
    guild_id: int | str,
    event_key: str,
    summary: str,
    details: str = "",
    actor_user_id: int | str | None = None,
    target_user_id: int | str | None = None,
    channel_id: int | str | None = None,
) -> None:
    event_id = uuid4().hex
    now = datetime.utcnow().isoformat(timespec="seconds")
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO guild_event_logs (
            event_id, guild_id, event_key, summary, details, actor_user_id, target_user_id, channel_id, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            str(guild_id),
            str(event_key).strip()[:64],
            str(summary or "").strip()[:500],
            str(details or "").strip()[:2000],
            str(actor_user_id or "").strip(),
            str(target_user_id or "").strip(),
            str(channel_id or "").strip(),
            now,
        ),
    )
    cursor.execute(
        """
        DELETE FROM guild_event_logs
        WHERE guild_id = ?
          AND event_id NOT IN (
              SELECT event_id
              FROM guild_event_logs
              WHERE guild_id = ?
              ORDER BY created_at DESC
              LIMIT 5000
          )
        """,
        (str(guild_id), str(guild_id)),
    )
    conn.commit()
    conn.close()


def get_guild_event_logs(guild_id: int | str, limit: int = 100) -> list[dict[str, str]]:
    clamped = max(1, min(int(limit), 500))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT created_at, event_key, summary, details, actor_user_id, target_user_id, channel_id
        FROM guild_event_logs
        WHERE guild_id = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (str(guild_id), clamped),
    )
    rows = cursor.fetchall()
    conn.close()
    return [
        {
            "created_at": str(created_at or ""),
            "event_key": str(event_key or ""),
            "summary": str(summary or ""),
            "details": str(details or ""),
            "actor_user_id": str(actor_user_id or ""),
            "target_user_id": str(target_user_id or ""),
            "channel_id": str(channel_id or ""),
        }
        for created_at, event_key, summary, details, actor_user_id, target_user_id, channel_id in rows
    ]
