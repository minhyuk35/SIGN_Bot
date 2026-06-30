"""주간 복권 — 매주 풀 적립 후 자동 추첨.

- /복권 · /복권 구매 [장수]
- 회차 = ISO 주(YYYY-Www). 1장 1,000P, 구매액의 70%가 상금 풀에 적립(30%는 소멸=싱크).
- 30분 루프가 회차가 바뀌면 직전 회차를 자동 추첨(티켓 수 가중) → 1/2/3등 50/30/20% 지급 + 공지.
- 참가자가 없으면 풀을 다음 회차로 이월.
"""
from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from . import hardcoded_config as cfg
from .database import get_db_connection
from .db_repo import add_user_points, deduct_user_points

KST = timezone(timedelta(hours=9))
TICKET_PRICE = 1000
POOL_RATE = 0.70           # 구매액 중 풀 적립 비율
MAX_TICKETS_PER_WEEK = 50  # 1인 주간 상한
PRIZE_SPLIT = [0.5, 0.3, 0.2]


def _now_kst() -> datetime:
    return datetime.now(KST)


def _round_id(dt: datetime | None = None) -> str:
    dt = dt or _now_kst()
    iso = dt.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def _next_draw_unix() -> int:
    now = _now_kst()
    days = (7 - now.weekday()) % 7 or 7  # 다음 월요일(weekday: Mon=0)
    nxt = (now + timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(nxt.timestamp())


def _ensure_tables() -> None:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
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
        cur.execute(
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
        conn.commit()
    except Exception as e:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        print(f"[Lottery] 테이블 생성 실패: {e}")
    finally:
        conn.close()


def _my_tickets(g: str, r: str, u: str) -> int:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute(
            "SELECT tickets FROM lottery_tickets WHERE guild_id=? AND round_id=? AND user_id=?",
            (g, r, u),
        )
        row = cur.fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def _round_totals(g: str, r: str) -> tuple[int, int, int]:
    """(총 티켓, 풀, 참가자수)"""
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("SELECT COALESCE(SUM(tickets),0), COUNT(*) FROM lottery_tickets WHERE guild_id=? AND round_id=?", (g, r))
        trow = cur.fetchone()
        total_tickets = int(trow[0]) if trow else 0
        players = int(trow[1]) if trow else 0
        cur.execute("SELECT pool FROM lottery_pool WHERE guild_id=? AND round_id=?", (g, r))
        prow = cur.fetchone()
        pool = int(prow[0]) if prow else 0
        return total_tickets, pool, players
    finally:
        conn.close()


def _buy(g: str, r: str, u: str, count: int) -> None:
    pool_add = int(count * TICKET_PRICE * POOL_RATE)
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO lottery_tickets (guild_id, round_id, user_id, tickets)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (guild_id, round_id, user_id) DO UPDATE SET
                tickets = lottery_tickets.tickets + EXCLUDED.tickets
            """,
            (g, r, u, count),
        )
        cur.execute(
            """
            INSERT INTO lottery_pool (guild_id, round_id, pool, settled)
            VALUES (?, ?, ?, 0)
            ON CONFLICT (guild_id, round_id) DO UPDATE SET
                pool = lottery_pool.pool + EXCLUDED.pool
            """,
            (g, r, pool_add),
        )
        conn.commit()
    finally:
        conn.close()


def _unsettled_rounds(g: str, current: str) -> list[tuple[str, int]]:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute(
            "SELECT round_id, pool FROM lottery_pool WHERE guild_id=? AND settled=0 AND round_id <> ?",
            (g, current),
        )
        return [(str(rid), int(pool)) for rid, pool in cur.fetchall()]
    finally:
        conn.close()


def _round_entrants(g: str, r: str) -> list[tuple[str, int]]:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("SELECT user_id, tickets FROM lottery_tickets WHERE guild_id=? AND round_id=?", (g, r))
        return [(str(uid), int(t)) for uid, t in cur.fetchall()]
    finally:
        conn.close()


def _mark_settled(g: str, r: str) -> None:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("UPDATE lottery_pool SET settled=1 WHERE guild_id=? AND round_id=?", (g, r))
        conn.commit()
    finally:
        conn.close()


def _rollover(g: str, to_round: str, amount: int) -> None:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO lottery_pool (guild_id, round_id, pool, settled)
            VALUES (?, ?, ?, 0)
            ON CONFLICT (guild_id, round_id) DO UPDATE SET
                pool = lottery_pool.pool + EXCLUDED.pool
            """,
            (g, to_round, amount),
        )
        conn.commit()
    finally:
        conn.close()


def _pick_winners(entrants: list[tuple[str, int]], n: int) -> list[str]:
    """티켓 수 가중, 중복 없이 최대 n명."""
    pool = list(entrants)
    winners: list[str] = []
    for _ in range(min(n, len(pool))):
        total = sum(t for _, t in pool)
        if total <= 0:
            break
        r = random.uniform(0, total)
        acc = 0.0
        for i, (uid, t) in enumerate(pool):
            acc += t
            if r <= acc:
                winners.append(uid)
                pool.pop(i)
                break
    return winners


class Lottery(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        _ensure_tables()
        self._draw_loop.start()

    def cog_unload(self):
        self._draw_loop.cancel()

    lottery_group = app_commands.Group(name="복권", description="주간 복권")

    @lottery_group.command(name="정보", description="이번 회차 복권 정보를 봅니다.")
    @app_commands.guild_only()
    async def info(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        r = _round_id()
        await interaction.response.defer(ephemeral=True)
        total, pool, players = await asyncio.to_thread(_round_totals, g, r)
        mine = await asyncio.to_thread(_my_tickets, g, r, u)
        chance = (mine / total * 100) if total else 0
        embed = discord.Embed(title="🎟️ 주간 복권", description=f"회차 **{r}**", color=0xFBBF24)
        embed.add_field(name="상금 풀", value=f"**{pool:,}** P", inline=True)
        embed.add_field(name="참가자", value=f"{players}명 · {total}장", inline=True)
        embed.add_field(name="내 티켓", value=f"{mine}장 (당첨확률 {chance:.1f}%)", inline=True)
        embed.add_field(name="가격", value=f"1장 {TICKET_PRICE:,}P · 주간 최대 {MAX_TICKETS_PER_WEEK}장", inline=False)
        embed.add_field(name="추첨", value=f"<t:{_next_draw_unix()}:R> (1·2·3등 50/30/20%)", inline=False)
        embed.set_footer(text="ASTRA · /복권 구매 [장수]")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @lottery_group.command(name="구매", description="복권을 구매합니다. (1장 1,000P)")
    @app_commands.describe(장수="구매할 장수")
    @app_commands.guild_only()
    async def buy(self, interaction: discord.Interaction, 장수: int):
        if not interaction.guild:
            return
        if 장수 <= 0:
            await interaction.response.send_message("1장 이상 구매해 주세요.", ephemeral=True)
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        r = _round_id()
        await interaction.response.defer(ephemeral=True)
        mine = await asyncio.to_thread(_my_tickets, g, r, u)
        if mine + 장수 > MAX_TICKETS_PER_WEEK:
            await interaction.followup.send(
                f"주간 최대 {MAX_TICKETS_PER_WEEK}장까지예요. (현재 {mine}장)", ephemeral=True
            )
            return
        cost = 장수 * TICKET_PRICE
        ok, remaining = await asyncio.to_thread(deduct_user_points, g, u, cost)
        if not ok:
            await interaction.followup.send(
                f"포인트가 부족해요. 필요 **{cost:,}P** (보유 {remaining:,}P)", ephemeral=True
            )
            return
        await asyncio.to_thread(_buy, g, r, u, 장수)
        total, pool, _ = await asyncio.to_thread(_round_totals, g, r)
        await interaction.followup.send(
            f"🎟️ 복권 **{장수}장** 구매! (내 티켓 {mine+장수}장) · 현재 상금 풀 **{pool:,}P**", ephemeral=True
        )

    # ── 자동 추첨 ─────────────────────────────────────────────────────
    @tasks.loop(minutes=30)
    async def _draw_loop(self):
        g = str(cfg.ALLOWED_GUILD_ID)
        current = _round_id()
        try:
            rounds = await asyncio.to_thread(_unsettled_rounds, g, current)
        except Exception as e:  # noqa: BLE001
            print(f"[Lottery] 회차 조회 실패: {e}")
            return
        for round_id, pool in rounds:
            try:
                await self._settle(g, round_id, pool, current)
            except Exception as e:  # noqa: BLE001
                print(f"[Lottery] 정산 실패({round_id}): {e}")

    @_draw_loop.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()

    async def _settle(self, g: str, round_id: str, pool: int, current: str):
        entrants = await asyncio.to_thread(_round_entrants, g, round_id)
        if not entrants or pool <= 0:
            # 참가자/풀 없음 → 이월 후 종료
            if pool > 0:
                await asyncio.to_thread(_rollover, g, current, pool)
            await asyncio.to_thread(_mark_settled, g, round_id)
            return

        winners = _pick_winners(entrants, len(PRIZE_SPLIT))
        awards: list[tuple[str, int]] = []
        given = 0
        for i, uid in enumerate(winners):
            prize = int(pool * PRIZE_SPLIT[i])
            awards.append((uid, prize))
            given += prize
        # 남은 잔액(소수 버림분 + 미지급 등수)은 1등에게
        if awards and given < pool:
            uid, prize = awards[0]
            awards[0] = (uid, prize + (pool - given))
        for uid, prize in awards:
            if prize > 0:
                await asyncio.to_thread(add_user_points, g, uid, prize)
        await asyncio.to_thread(_mark_settled, g, round_id)
        await self._announce(round_id, pool, awards)

    async def _announce(self, round_id: str, pool: int, awards: list[tuple[str, int]]):
        try:
            channel_id = int(cfg.MAIN_CHAT_CHANNEL_ID)
        except (ValueError, TypeError):
            return
        channel = self.bot.get_channel(channel_id)
        if not isinstance(channel, discord.abc.Messageable):
            return
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, (uid, prize) in enumerate(awards):
            medal = medals[i] if i < len(medals) else "🎖️"
            lines.append(f"{medal} <@{uid}> — **{prize:,} P**")
        embed = discord.Embed(
            title=f"🎉 주간 복권 추첨 결과 · {round_id}",
            description=f"상금 풀 **{pool:,} P**\n\n" + "\n".join(lines),
            color=0xFBBF24,
        )
        embed.set_footer(text="ASTRA · 이번 주도 /복권 구매 로 도전하세요!")
        try:
            await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(Lottery(bot))
