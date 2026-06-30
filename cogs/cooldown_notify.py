"""명령어 쿨타임이 끝나면 해당 유저에게 DM으로 알려준다.

- 다른 코그가 `bot.get_cog("CooldownNotify").schedule(user_id, key, seconds, label)` 로 예약한다.
- 예약은 DB(cooldown_notifications)에 저장되어 봇이 재시작돼도 유지된다.
- 백그라운드 루프가 20초마다 만료된 예약을 찾아 DM을 보내고 행을 지운다.
- (user_id, key) 가 같으면 갱신(upsert)되어 항상 가장 최근 쿨타임만 알림한다.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands, tasks

from .database import get_db_connection


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_table() -> None:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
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
        conn.commit()
    except Exception as e:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        print(f"[CooldownNotify] 테이블 생성 실패: {e}")
    finally:
        conn.close()


def _db_upsert(user_id: str, cd_key: str, label: str, fire_at_iso: str) -> None:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO cooldown_notifications (user_id, cd_key, label, fire_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (user_id, cd_key) DO UPDATE SET
                label = EXCLUDED.label,
                fire_at = EXCLUDED.fire_at
            """,
            (user_id, cd_key, label, fire_at_iso),
        )
        conn.commit()
    finally:
        conn.close()


def _db_fetch_all() -> list[tuple]:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT user_id, cd_key, label, fire_at FROM cooldown_notifications")
        return list(cur.fetchall())
    finally:
        conn.close()


def _db_delete(user_id: str, cd_key: str) -> None:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "DELETE FROM cooldown_notifications WHERE user_id = ? AND cd_key = ?",
            (user_id, cd_key),
        )
        conn.commit()
    finally:
        conn.close()


class CooldownNotify(commands.Cog):
    """명령어 쿨타임 종료 DM 알림."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        _ensure_table()
        self._tick.start()

    def cog_unload(self):
        self._tick.cancel()

    async def schedule(self, user_id: int, cd_key: str, seconds_from_now: float, label: str) -> None:
        """seconds_from_now 후에 user에게 '<label> 쿨타임 종료' DM을 예약한다(중복 시 갱신)."""
        try:
            seconds_from_now = float(seconds_from_now)
        except (TypeError, ValueError):
            return
        if seconds_from_now <= 0:
            return
        fire_dt = _utcnow().replace(microsecond=0) + timedelta(seconds=seconds_from_now)
        try:
            await asyncio.to_thread(_db_upsert, str(user_id), cd_key, label, fire_dt.isoformat())
        except Exception as e:  # noqa: BLE001
            print(f"[CooldownNotify] 예약 실패({cd_key}): {e}")

    @tasks.loop(seconds=20)
    async def _tick(self):
        try:
            rows = await asyncio.to_thread(_db_fetch_all)
        except Exception as e:  # noqa: BLE001
            print(f"[CooldownNotify] 조회 실패: {e}")
            return
        now = _utcnow()
        for user_id, cd_key, label, fire_at in rows:
            try:
                fire_dt = datetime.fromisoformat(str(fire_at))
                if fire_dt.tzinfo is None:
                    fire_dt = fire_dt.replace(tzinfo=timezone.utc)
            except Exception:  # noqa: BLE001
                await asyncio.to_thread(_db_delete, str(user_id), str(cd_key))
                continue
            if fire_dt > now:
                continue
            await self._notify(int(user_id), str(label))
            await asyncio.to_thread(_db_delete, str(user_id), str(cd_key))

    @_tick.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()

    async def _notify(self, user_id: int, label: str) -> None:
        try:
            user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
        except discord.HTTPException:
            return
        if user is None:
            return
        embed = discord.Embed(
            title="⏰ 쿨타임 종료",
            description=f"**{label}** 쿨타임이 끝났어요! 이제 다시 사용할 수 있습니다.",
            color=0x22D3EE,
        )
        embed.set_footer(text="ASTRA · 쿨타임 알림")
        try:
            await user.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            pass  # DM 차단 등 — 조용히 무시


async def setup(bot: commands.Bot):
    await bot.add_cog(CooldownNotify(bot))
