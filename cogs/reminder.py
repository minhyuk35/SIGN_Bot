"""개인 리마인더 — 지정한 시간 뒤에 DM으로 알려준다.

- /리마인더 추가 [시간] [내용]  (예: 30분 / 1시간30분 / 2시간 / 1일)
- /리마인더 목록 · /리마인더 취소 [번호]
- AI DM 에서도 schedule() 를 호출해 예약할 수 있다.
- 예약은 DB(reminders)에 저장되어 재시작에도 유지되고, 30초 루프가 만료분을 DM 발송한다.
"""
from __future__ import annotations

import asyncio
import re
import uuid
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .database import get_db_connection

MAX_PER_USER = 10               # 1인 동시 예약 상한
MAX_SECONDS = 30 * 24 * 60 * 60  # 최대 30일

_DURATION_RE = re.compile(r"(\d+)\s*(일|시간|시|분|초|d|h|m|s)", re.IGNORECASE)
_UNIT_SECONDS = {
    "일": 86400, "d": 86400,
    "시간": 3600, "시": 3600, "h": 3600,
    "분": 60, "m": 60,
    "초": 1, "s": 1,
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_duration(text: str) -> int | None:
    """'1시간30분' 같은 한국어/약자 기간을 초로. 못 파싱하면 None(단, 순수 숫자는 분으로)."""
    text = (text or "").strip()
    if not text:
        return None
    total = 0
    matched = False
    for num, unit in _DURATION_RE.findall(text):
        total += int(num) * _UNIT_SECONDS[unit.lower()]
        matched = True
    if not matched:
        if text.isdigit():
            total = int(text) * 60  # 숫자만 → 분
        else:
            return None
    if total <= 0:
        return None
    return min(total, MAX_SECONDS)


def _ensure_table() -> None:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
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
        conn.commit()
    except Exception as e:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        print(f"[Reminder] 테이블 생성 실패: {e}")
    finally:
        conn.close()


def _db_insert(reminder_id: str, user_id: str, message: str, fire_at: str, created_at: str) -> None:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO reminders (reminder_id, user_id, message, fire_at, created_at) VALUES (?, ?, ?, ?, ?)",
            (reminder_id, user_id, message, fire_at, created_at),
        )
        conn.commit()
    finally:
        conn.close()


def _db_count(user_id: str) -> int:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM reminders WHERE user_id = ?", (user_id,))
        row = cur.fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def _db_list(user_id: str) -> list[tuple]:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT reminder_id, message, fire_at FROM reminders WHERE user_id = ? ORDER BY fire_at",
            (user_id,),
        )
        return list(cur.fetchall())
    finally:
        conn.close()


def _db_delete(reminder_id: str) -> None:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM reminders WHERE reminder_id = ?", (reminder_id,))
        conn.commit()
    finally:
        conn.close()


def _db_fetch_all() -> list[tuple]:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT reminder_id, user_id, message, fire_at FROM reminders")
        return list(cur.fetchall())
    finally:
        conn.close()


class Reminder(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        _ensure_table()
        self._tick.start()

    def cog_unload(self):
        self._tick.cancel()

    # ── 공개 API (AI DM 등에서 재사용) ─────────────────────────────────
    async def schedule(self, user_id: int, message: str, seconds: float) -> dict:
        """seconds 후에 user에게 '리마인더: message' DM 예약. 결과 dict 반환."""
        try:
            seconds = float(seconds)
        except (TypeError, ValueError):
            return {"ok": False, "error": "시간을 이해하지 못했어요."}
        if seconds <= 0:
            return {"ok": False, "error": "시간이 0보다 커야 해요."}
        seconds = min(seconds, MAX_SECONDS)
        message = (message or "").strip() or "(내용 없음)"
        message = message[:300]

        count = await asyncio.to_thread(_db_count, str(user_id))
        if count >= MAX_PER_USER:
            return {"ok": False, "error": f"예약은 최대 {MAX_PER_USER}개까지 가능해요."}

        fire_dt = _utcnow().replace(microsecond=0) + timedelta(seconds=seconds)
        rid = uuid.uuid4().hex
        await asyncio.to_thread(
            _db_insert, rid, str(user_id), message, fire_dt.isoformat(), _utcnow().isoformat()
        )
        return {"ok": True, "fire_at": fire_dt, "message": message, "reminder_id": rid}

    # ── 슬래시 명령 ───────────────────────────────────────────────────
    reminder_group = app_commands.Group(name="리마인더", description="개인 리마인더(알림) 설정")

    @reminder_group.command(name="추가", description="지정한 시간 뒤에 DM으로 알려줍니다. (예: 30분, 1시간30분)")
    @app_commands.describe(시간="예: 30분 · 1시간30분 · 2시간 · 1일", 내용="알림 내용")
    async def add(self, interaction: discord.Interaction, 시간: str, 내용: str):
        seconds = parse_duration(시간)
        if seconds is None:
            await interaction.response.send_message(
                "시간을 이해하지 못했어요. 예: `30분`, `1시간30분`, `2시간`, `1일`", ephemeral=True
            )
            return
        res = await self.schedule(interaction.user.id, 내용, seconds)
        if not res["ok"]:
            await interaction.response.send_message(res["error"], ephemeral=True)
            return
        ts = int(res["fire_at"].timestamp())
        embed = discord.Embed(
            title="⏰ 리마인더 예약 완료",
            description=f"<t:{ts}:R> (<t:{ts}:f>)에 DM으로 알려드릴게요.",
            color=0x22D3EE,
        )
        embed.add_field(name="내용", value=res["message"], inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @reminder_group.command(name="목록", description="내가 예약한 리마인더를 봅니다.")
    async def list_reminders(self, interaction: discord.Interaction):
        rows = await asyncio.to_thread(_db_list, str(interaction.user.id))
        if not rows:
            await interaction.response.send_message("예약된 리마인더가 없어요.", ephemeral=True)
            return
        lines = []
        for i, (_, message, fire_at) in enumerate(rows, start=1):
            try:
                ts = int(datetime.fromisoformat(fire_at).replace(tzinfo=timezone.utc).timestamp()) \
                    if datetime.fromisoformat(fire_at).tzinfo is None \
                    else int(datetime.fromisoformat(fire_at).timestamp())
            except Exception:  # noqa: BLE001
                ts = 0
            when = f"<t:{ts}:R>" if ts else "?"
            lines.append(f"`{i}.` {when} — {message}")
        embed = discord.Embed(title="⏰ 내 리마인더", description="\n".join(lines), color=0x22D3EE)
        embed.set_footer(text="취소: /리마인더 취소 [번호]")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @reminder_group.command(name="취소", description="번호로 리마인더를 취소합니다. (/리마인더 목록 의 번호)")
    @app_commands.describe(번호="목록에서 본 번호")
    async def cancel(self, interaction: discord.Interaction, 번호: int):
        rows = await asyncio.to_thread(_db_list, str(interaction.user.id))
        if 번호 < 1 or 번호 > len(rows):
            await interaction.response.send_message("그 번호의 리마인더가 없어요. `/리마인더 목록` 으로 확인해 주세요.", ephemeral=True)
            return
        reminder_id, message, _ = rows[번호 - 1]
        await asyncio.to_thread(_db_delete, reminder_id)
        await interaction.response.send_message(f"취소했어요: ~~{message}~~", ephemeral=True)

    # ── 발송 루프 ─────────────────────────────────────────────────────
    @tasks.loop(seconds=30)
    async def _tick(self):
        try:
            rows = await asyncio.to_thread(_db_fetch_all)
        except Exception as e:  # noqa: BLE001
            print(f"[Reminder] 조회 실패: {e}")
            return
        now = _utcnow()
        for reminder_id, user_id, message, fire_at in rows:
            try:
                fire_dt = datetime.fromisoformat(str(fire_at))
                if fire_dt.tzinfo is None:
                    fire_dt = fire_dt.replace(tzinfo=timezone.utc)
            except Exception:  # noqa: BLE001
                await asyncio.to_thread(_db_delete, str(reminder_id))
                continue
            if fire_dt > now:
                continue
            await self._notify(int(user_id), str(message))
            await asyncio.to_thread(_db_delete, str(reminder_id))

    @_tick.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()

    async def _notify(self, user_id: int, message: str) -> None:
        try:
            user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
        except discord.HTTPException:
            return
        if user is None:
            return
        embed = discord.Embed(title="⏰ 리마인더", description=message, color=0xFBBF24)
        embed.set_footer(text="ASTRA · 리마인더")
        try:
            await user.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(Reminder(bot))
