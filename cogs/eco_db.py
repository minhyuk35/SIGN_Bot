"""ASTRA 통합 생태계 — DB 헬퍼 (Phase 1: 도감 eco_dex / 인벤 eco_inventory)."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from .database import get_db_connection


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ─── 도감 ────────────────────────────────────────────────────────────────────
def add_catch(guild_id: str, user_id: str, creature_id: str) -> bool:
    """포획 기록. 처음 잡은 종이면 True(첫 포획)."""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT count FROM eco_dex WHERE guild_id = ? AND user_id = ? AND creature_id = ?",
        (guild_id, user_id, creature_id),
    )
    row = cur.fetchone()
    first = row is None
    if first:
        cur.execute(
            "INSERT INTO eco_dex (guild_id, user_id, creature_id, count, first_caught_at) VALUES (?, ?, ?, ?, ?)",
            (guild_id, user_id, creature_id, 1, _now()),
        )
    else:
        cur.execute(
            "UPDATE eco_dex SET count = count + 1 WHERE guild_id = ? AND user_id = ? AND creature_id = ?",
            (guild_id, user_id, creature_id),
        )
    conn.commit()
    conn.close()
    return first


def get_dex(guild_id: str, user_id: str) -> dict[str, int]:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT creature_id, count FROM eco_dex WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )
    rows = cur.fetchall()
    conn.close()
    return {str(cid): int(c) for cid, c in rows}


# ─── 인벤토리(재료/작물/음식/아이템 통합) ──────────────────────────────────────
def add_item(guild_id: str, user_id: str, item_key: str, qty: int) -> int:
    """수량 증감(음수 가능). 0 미만으로 떨어지지 않게 가드. 변경 후 수량 반환."""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT qty FROM eco_inventory WHERE guild_id = ? AND user_id = ? AND item_key = ?",
        (guild_id, user_id, item_key),
    )
    row = cur.fetchone()
    if row is None:
        new_qty = max(0, qty)
        cur.execute(
            "INSERT INTO eco_inventory (guild_id, user_id, item_key, qty) VALUES (?, ?, ?, ?)",
            (guild_id, user_id, item_key, new_qty),
        )
    else:
        new_qty = max(0, int(row[0]) + qty)
        cur.execute(
            "UPDATE eco_inventory SET qty = ? WHERE guild_id = ? AND user_id = ? AND item_key = ?",
            (new_qty, guild_id, user_id, item_key),
        )
    conn.commit()
    conn.close()
    return new_qty


def get_inventory(guild_id: str, user_id: str) -> dict[str, int]:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT item_key, qty FROM eco_inventory WHERE guild_id = ? AND user_id = ? AND qty > 0",
        (guild_id, user_id),
    )
    rows = cur.fetchall()
    conn.close()
    return {str(k): int(q) for k, q in rows}


def _inv_upsert(cur, guild_id, user_id, item_key, delta):
    cur.execute(
        "SELECT qty FROM eco_inventory WHERE guild_id = ? AND user_id = ? AND item_key = ?",
        (guild_id, user_id, item_key),
    )
    row = cur.fetchone()
    if row is None:
        cur.execute(
            "INSERT INTO eco_inventory (guild_id, user_id, item_key, qty) VALUES (?, ?, ?, ?)",
            (guild_id, user_id, item_key, max(0, delta)),
        )
    else:
        cur.execute(
            "UPDATE eco_inventory SET qty = ? WHERE guild_id = ? AND user_id = ? AND item_key = ?",
            (max(0, int(row[0]) + delta), guild_id, user_id, item_key),
        )


def _points_credit(cur, guild_id, user_id, delta):
    cur.execute("SELECT points FROM points WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
    row = cur.fetchone()
    if row is None:
        cur.execute(
            "INSERT INTO points (guild_id, user_id, points) VALUES (?, ?, ?)",
            (guild_id, user_id, max(0, delta)),
        )
    else:
        cur.execute(
            "UPDATE points SET points = ? WHERE guild_id = ? AND user_id = ?",
            (max(0, int(row[0]) + delta), guild_id, user_id),
        )


# ─── 음성 누적 ─────────────────────────────────────────────────────────────────
def get_voice_total(guild_id: str, user_id: str) -> int:
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT total_seconds FROM eco_voice WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
    row = cur.fetchone(); conn.close()
    return int(row[0]) if row else 0


def add_voice_seconds(guild_id: str, user_id: str, seconds: int):
    if seconds <= 0:
        return
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT total_seconds FROM eco_voice WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
    row = cur.fetchone()
    if row is None:
        cur.execute("INSERT INTO eco_voice (guild_id, user_id, total_seconds) VALUES (?, ?, ?)", (guild_id, user_id, int(seconds)))
    else:
        cur.execute("UPDATE eco_voice SET total_seconds = total_seconds + ? WHERE guild_id = ? AND user_id = ?", (int(seconds), guild_id, user_id))
    conn.commit(); conn.close()


# ─── 스킬 ──────────────────────────────────────────────────────────────────────
def get_skill(guild_id: str, user_id: str, skill_key: str) -> tuple[int, int]:
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT level, exp FROM eco_skills WHERE guild_id = ? AND user_id = ? AND skill_key = ?", (guild_id, user_id, skill_key))
    row = cur.fetchone(); conn.close()
    return (int(row[0]), int(row[1])) if row else (1, 0)


def set_skill(guild_id: str, user_id: str, skill_key: str, level: int, exp: int):
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT 1 FROM eco_skills WHERE guild_id = ? AND user_id = ? AND skill_key = ?", (guild_id, user_id, skill_key))
    if cur.fetchone() is None:
        cur.execute("INSERT INTO eco_skills (guild_id, user_id, skill_key, level, exp) VALUES (?, ?, ?, ?, ?)", (guild_id, user_id, skill_key, level, exp))
    else:
        cur.execute("UPDATE eco_skills SET level = ?, exp = ? WHERE guild_id = ? AND user_id = ? AND skill_key = ?", (level, exp, guild_id, user_id, skill_key))
    conn.commit(); conn.close()


# ─── 농장(밭) ──────────────────────────────────────────────────────────────────
def get_plot_count(guild_id: str, user_id: str) -> int:
    lvl, _ = get_skill(guild_id, user_id, "farm_plots")
    return max(3, lvl)


def set_plot_count(guild_id: str, user_id: str, count: int):
    set_skill(guild_id, user_id, "farm_plots", count, 0)


def get_plots(guild_id: str, user_id: str) -> dict[int, dict]:
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT plot_index, seed_key, plant_voice, planted_at FROM eco_farm_plots WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
    rows = cur.fetchall(); conn.close()
    out: dict[int, dict] = {}
    for idx, seed_key, plant_voice, planted_at in rows:
        if seed_key:
            out[int(idx)] = {"seed_key": str(seed_key), "plant_voice": int(plant_voice), "planted_at": planted_at}
    return out


def plant_seed(guild_id: str, user_id: str, plot_index: int, seed_key: str, plant_voice: int):
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT 1 FROM eco_farm_plots WHERE guild_id = ? AND user_id = ? AND plot_index = ?", (guild_id, user_id, plot_index))
    if cur.fetchone() is None:
        cur.execute("INSERT INTO eco_farm_plots (guild_id, user_id, plot_index, seed_key, plant_voice, planted_at) VALUES (?, ?, ?, ?, ?, ?)", (guild_id, user_id, plot_index, seed_key, plant_voice, _now()))
    else:
        cur.execute("UPDATE eco_farm_plots SET seed_key = ?, plant_voice = ?, planted_at = ? WHERE guild_id = ? AND user_id = ? AND plot_index = ?", (seed_key, plant_voice, _now(), guild_id, user_id, plot_index))
    conn.commit(); conn.close()


def clear_plot(guild_id: str, user_id: str, plot_index: int):
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("UPDATE eco_farm_plots SET seed_key = NULL WHERE guild_id = ? AND user_id = ? AND plot_index = ?", (guild_id, user_id, plot_index))
    conn.commit(); conn.close()


# ─── 제작(요리) — 원자적 ────────────────────────────────────────────────────────
def craft(guild_id: str, user_id: str, ingredients: dict, result_key: str, result_qty: int) -> bool:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        for key, need in ingredients.items():
            cur.execute("SELECT qty FROM eco_inventory WHERE guild_id = ? AND user_id = ? AND item_key = ?", (guild_id, user_id, key))
            row = cur.fetchone()
            if row is None or int(row[0]) < need:
                conn.rollback(); return False
        for key, need in ingredients.items():
            _inv_upsert(cur, guild_id, user_id, key, -need)
        _inv_upsert(cur, guild_id, user_id, result_key, result_qty)
        conn.commit(); return True
    except Exception:
        conn.rollback(); raise
    finally:
        conn.close()


# ─── 포인트로 구매 + 아이템 지급 — 원자적 (씨앗상점/가챠) ───────────────────────
def spend_points_and_add_items(guild_id: str, user_id: str, cost: int, items: list[tuple[str, int]]) -> bool:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("SELECT points FROM points WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
        row = cur.fetchone()
        cur_points = int(row[0]) if row else 0
        if cur_points < cost:
            conn.rollback(); return False
        _points_credit(cur, guild_id, user_id, -cost)
        for key, qty in items:
            _inv_upsert(cur, guild_id, user_id, key, qty)
        conn.commit(); return True
    except Exception:
        conn.rollback(); raise
    finally:
        conn.close()


# ─── 마켓 ──────────────────────────────────────────────────────────────────────
def create_listing(guild_id: str, seller_id: str, item_key: str, qty: int, price: int) -> str | None:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("SELECT qty FROM eco_inventory WHERE guild_id = ? AND user_id = ? AND item_key = ?", (guild_id, seller_id, item_key))
        row = cur.fetchone()
        if row is None or int(row[0]) < qty:
            conn.rollback(); return None
        _inv_upsert(cur, guild_id, seller_id, item_key, -qty)  # 에스크로
        listing_id = uuid4().hex
        cur.execute(
            "INSERT INTO eco_market (listing_id, guild_id, seller_id, item_key, qty, price, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'open', ?)",
            (listing_id, guild_id, seller_id, item_key, qty, price, _now()),
        )
        conn.commit(); return listing_id
    except Exception:
        conn.rollback(); raise
    finally:
        conn.close()


def get_open_listings(guild_id: str, limit: int = 25) -> list[dict]:
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT listing_id, seller_id, item_key, qty, price FROM eco_market WHERE guild_id = ? AND status = 'open' ORDER BY created_at LIMIT ?", (guild_id, limit))
    rows = cur.fetchall(); conn.close()
    return [{"listing_id": str(a), "seller_id": str(b), "item_key": str(c), "qty": int(d), "price": int(e)} for a, b, c, d, e in rows]


def buy_listing(guild_id: str, buyer_id: str, listing_id: str) -> tuple[bool, object]:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("SELECT seller_id, item_key, qty, price FROM eco_market WHERE listing_id = ? AND guild_id = ? AND status = 'open'", (listing_id, guild_id))
        row = cur.fetchone()
        if not row:
            conn.rollback(); return False, "판매 중인 매물이 아닙니다."
        seller_id, item_key, qty, price = str(row[0]), str(row[1]), int(row[2]), int(row[3])
        if seller_id == buyer_id:
            conn.rollback(); return False, "자기 매물은 구매할 수 없습니다."
        cur.execute("SELECT points FROM points WHERE guild_id = ? AND user_id = ?", (guild_id, buyer_id))
        prow = cur.fetchone()
        if (int(prow[0]) if prow else 0) < price:
            conn.rollback(); return False, "포인트가 부족합니다."
        # 레이스 가드: 매물 선점
        cur.execute("UPDATE eco_market SET status = 'sold' WHERE listing_id = ? AND status = 'open'", (listing_id,))
        if cur.rowcount != 1:
            conn.rollback(); return False, "이미 판매된 매물입니다."
        _points_credit(cur, guild_id, buyer_id, -price)
        _points_credit(cur, guild_id, seller_id, price)
        _inv_upsert(cur, guild_id, buyer_id, item_key, qty)
        conn.commit()
        return True, {"seller_id": seller_id, "item_key": item_key, "qty": qty, "price": price}
    except Exception:
        conn.rollback(); raise
    finally:
        conn.close()


def cancel_listing(guild_id: str, seller_id: str, listing_id: str) -> bool:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("SELECT item_key, qty FROM eco_market WHERE listing_id = ? AND guild_id = ? AND seller_id = ? AND status = 'open'", (listing_id, guild_id, seller_id))
        row = cur.fetchone()
        if not row:
            conn.rollback(); return False
        item_key, qty = str(row[0]), int(row[1])
        cur.execute("UPDATE eco_market SET status = 'cancelled' WHERE listing_id = ? AND status = 'open'", (listing_id,))
        if cur.rowcount != 1:
            conn.rollback(); return False
        _inv_upsert(cur, guild_id, seller_id, item_key, qty)
        conn.commit(); return True
    except Exception:
        conn.rollback(); raise
    finally:
        conn.close()


# ─── 펫 ────────────────────────────────────────────────────────────────────────
def _pet_row_to_dict(row) -> dict:
    return {
        "pet_id": str(row[0]), "species": str(row[1]), "nickname": row[2],
        "level": int(row[3]), "exp": int(row[4]), "intimacy": int(row[5]), "active": int(row[6]) == 1,
    }


def get_pets(guild_id: str, user_id: str) -> list[dict]:
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT pet_id, species, nickname, level, exp, intimacy, active FROM eco_pets WHERE guild_id = ? AND user_id = ? ORDER BY created_at", (guild_id, user_id))
    rows = cur.fetchall(); conn.close()
    return [_pet_row_to_dict(r) for r in rows]


def get_pet(pet_id: str) -> dict | None:
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT pet_id, species, nickname, level, exp, intimacy, active, guild_id, user_id FROM eco_pets WHERE pet_id = ?", (pet_id,))
    row = cur.fetchone(); conn.close()
    if not row:
        return None
    d = _pet_row_to_dict(row)
    d["guild_id"] = str(row[7]); d["user_id"] = str(row[8])
    return d


def get_active_pet(guild_id: str, user_id: str) -> dict | None:
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT pet_id, species, nickname, level, exp, intimacy, active FROM eco_pets WHERE guild_id = ? AND user_id = ? AND active = 1 LIMIT 1", (guild_id, user_id))
    row = cur.fetchone(); conn.close()
    return _pet_row_to_dict(row) if row else None


def create_pet(guild_id: str, user_id: str, species: str) -> str:
    pet_id = uuid4().hex
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM eco_pets WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
    active = 1 if int(cur.fetchone()[0]) == 0 else 0  # 첫 펫이면 자동 활성
    cur.execute(
        "INSERT INTO eco_pets (pet_id, guild_id, user_id, species, nickname, level, exp, intimacy, active, created_at) VALUES (?, ?, ?, ?, ?, 1, 0, 0, ?, ?)",
        (pet_id, guild_id, user_id, species, None, active, _now()),
    )
    conn.commit(); conn.close()
    return pet_id


def set_active_pet(guild_id: str, user_id: str, pet_id: str) -> bool:
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT 1 FROM eco_pets WHERE pet_id = ? AND guild_id = ? AND user_id = ?", (pet_id, guild_id, user_id))
    if cur.fetchone() is None:
        conn.close(); return False
    cur.execute("UPDATE eco_pets SET active = 0 WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
    cur.execute("UPDATE eco_pets SET active = 1 WHERE pet_id = ?", (pet_id,))
    conn.commit(); conn.close()
    return True


def update_pet(pet_id: str, level: int, exp: int, intimacy: int):
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("UPDATE eco_pets SET level = ?, exp = ?, intimacy = ? WHERE pet_id = ?", (level, exp, intimacy, pet_id))
    conn.commit(); conn.close()


def set_pet_species(pet_id: str, species: str) -> None:
    """진화 등으로 펫의 종(species)을 변경한다. 레벨/경험치/친밀도는 유지."""
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("UPDATE eco_pets SET species = ? WHERE pet_id = ?", (species, pet_id))
    conn.commit(); conn.close()


def rename_pet(pet_id: str, nickname: str) -> bool:
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("UPDATE eco_pets SET nickname = ? WHERE pet_id = ?", (nickname, pet_id))
    ok = cur.rowcount == 1
    conn.commit(); conn.close()
    return ok


# ─── 일일 캡 ───────────────────────────────────────────────────────────────────
def incr_cap(guild_id: str, user_id: str, action: str, day: str, limit: int) -> bool:
    """오늘 사용량이 limit 미만이면 +1 하고 True, 아니면 False."""
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT count FROM eco_cooldowns WHERE guild_id = ? AND user_id = ? AND action = ? AND day = ?", (guild_id, user_id, action, day))
    row = cur.fetchone()
    count = int(row[0]) if row else 0
    if count >= limit:
        conn.close(); return False
    if row is None:
        cur.execute("INSERT INTO eco_cooldowns (guild_id, user_id, action, day, count) VALUES (?, ?, ?, ?, 1)", (guild_id, user_id, action, day))
    else:
        cur.execute("UPDATE eco_cooldowns SET count = count + 1 WHERE guild_id = ? AND user_id = ? AND action = ? AND day = ?", (guild_id, user_id, action, day))
    conn.commit(); conn.close()
    return True


# ─── 시즌 ──────────────────────────────────────────────────────────────────────
def add_season_score(guild_id: str, user_id: str, season_id: str, points: int):
    if points <= 0:
        return
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT score FROM eco_season WHERE guild_id = ? AND user_id = ? AND season_id = ?", (guild_id, user_id, season_id))
    if cur.fetchone() is None:
        cur.execute("INSERT INTO eco_season (guild_id, user_id, season_id, score) VALUES (?, ?, ?, ?)", (guild_id, user_id, season_id, int(points)))
    else:
        cur.execute("UPDATE eco_season SET score = score + ? WHERE guild_id = ? AND user_id = ? AND season_id = ?", (int(points), guild_id, user_id, season_id))
    conn.commit(); conn.close()


def get_season_top(guild_id: str, season_id: str, limit: int = 10) -> list[tuple[str, int]]:
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT user_id, score FROM eco_season WHERE guild_id = ? AND season_id = ? AND score > 0 AND user_id <> '__settled__' ORDER BY score DESC LIMIT ?", (guild_id, season_id, limit))
    rows = cur.fetchall(); conn.close()
    return [(str(u), int(s)) for u, s in rows]


def is_season_settled(guild_id: str, season_id: str) -> bool:
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("SELECT 1 FROM eco_season WHERE guild_id = ? AND user_id = '__settled__' AND season_id = ?", (guild_id, season_id))
    r = cur.fetchone(); conn.close()
    return r is not None


def mark_season_settled(guild_id: str, season_id: str):
    add_season_score(guild_id, "__settled__", season_id, 1)
