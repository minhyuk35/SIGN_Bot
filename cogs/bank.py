"""은행 / 이자 — 포인트를 예치하면 시간당 이자가 붙는다.

- /은행 · /은행 입금 [금액] · /은행 출금 [금액]
- 이자는 상시 루프 없이 'lazy 정산'(접근할 때마다 경과 시간만큼 계산)으로 처리 → 무료 티어 친화.
- 일 이자율 0.5%/일(단리), 예치 상한으로 무한 적립 방지. 이자는 신규 발행.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from .database import get_db_connection
from .db_repo import add_user_points, deduct_user_points

DAILY_RATE = 0.005          # 0.5% / 일
BANK_MAX = 1_000_000        # 예치 상한(이 이상은 예치/이자 없음)
CURRENCY = "P"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_table() -> None:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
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
        conn.commit()
    except Exception as e:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        print(f"[Bank] 테이블 생성 실패: {e}")
    finally:
        conn.close()


def _get_account(g: str, u: str) -> tuple[int, str | None]:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT balance, last_accrued_at FROM bank_accounts WHERE guild_id = ? AND user_id = ?",
            (g, u),
        )
        row = cur.fetchone()
        if not row:
            return 0, None
        return int(row[0]), (row[1] if row[1] else None)
    finally:
        conn.close()


def _set_account(g: str, u: str, balance: int, last_iso: str) -> None:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO bank_accounts (guild_id, user_id, balance, last_accrued_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (guild_id, user_id) DO UPDATE SET
                balance = EXCLUDED.balance,
                last_accrued_at = EXCLUDED.last_accrued_at
            """,
            (g, u, balance, last_iso),
        )
        conn.commit()
    finally:
        conn.close()


def _accrue(g: str, u: str) -> tuple[int, int]:
    """경과 시간만큼 이자를 정산하고 (현재 예치금, 이번에 붙은 이자)를 반환."""
    balance, last_iso = _get_account(g, u)
    now = _utcnow()
    if balance <= 0 or balance >= BANK_MAX:
        # 계좌가 없거나(0) 상한이면 시각만 맞춰두고 종료
        if last_iso is None and balance > 0:
            _set_account(g, u, balance, now.isoformat())
        return balance, 0
    if not last_iso:
        _set_account(g, u, balance, now.isoformat())
        return balance, 0
    try:
        last = datetime.fromisoformat(last_iso)
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        _set_account(g, u, balance, now.isoformat())
        return balance, 0
    elapsed = (now - last).total_seconds()
    if elapsed <= 0:
        return balance, 0
    interest = int(balance * DAILY_RATE * (elapsed / 86400.0))
    if interest <= 0:
        # 아직 1P 미만 — 시각을 갱신하지 않아 시간이 계속 누적되게 둔다
        return balance, 0
    new_balance = min(BANK_MAX, balance + interest)
    interest = new_balance - balance
    _set_account(g, u, new_balance, now.isoformat())
    return new_balance, interest


class Bank(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        _ensure_table()

    bank_group = app_commands.Group(name="은행", description="포인트 예치 · 이자")

    @bank_group.command(name="보기", description="내 예치금과 이자 정보를 확인합니다.")
    @app_commands.guild_only()
    async def view(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        await interaction.response.defer(ephemeral=True)
        balance, interest = await asyncio.to_thread(_accrue, g, u)
        wallet = await asyncio.to_thread(_wallet, g, u)
        embed = discord.Embed(title="🏦 ASTRA 은행", color=0x22D3EE)
        embed.add_field(name="예치금", value=f"**{balance:,}** {CURRENCY}", inline=True)
        embed.add_field(name="지갑", value=f"{wallet:,} {CURRENCY}", inline=True)
        embed.add_field(name="일 이자율", value=f"{DAILY_RATE*100:.1f}% / 일", inline=True)
        if interest > 0:
            embed.description = f"💰 그동안 이자 **+{interest:,} {CURRENCY}** 가 붙었어요!"
        embed.set_footer(text=f"예치 상한 {BANK_MAX:,} {CURRENCY} · /은행 입금·출금")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @bank_group.command(name="입금", description="지갑 포인트를 예치합니다.")
    @app_commands.describe(금액="예치할 포인트")
    @app_commands.guild_only()
    async def deposit(self, interaction: discord.Interaction, 금액: int):
        if not interaction.guild:
            return
        if 금액 <= 0:
            await interaction.response.send_message("1 이상을 입력해 주세요.", ephemeral=True)
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        await interaction.response.defer(ephemeral=True)
        balance, _ = await asyncio.to_thread(_accrue, g, u)
        if balance + 금액 > BANK_MAX:
            await interaction.followup.send(
                f"예치 상한을 넘어요. 최대 **{BANK_MAX:,}** {CURRENCY} 까지 (현재 {balance:,}).", ephemeral=True
            )
            return
        ok, remaining = await asyncio.to_thread(deduct_user_points, g, u, 금액)
        if not ok:
            await interaction.followup.send(
                f"지갑 포인트가 부족해요. (보유 {remaining:,} {CURRENCY})", ephemeral=True
            )
            return
        new_balance = balance + 금액
        await asyncio.to_thread(_set_account, g, u, new_balance, _utcnow().isoformat())
        await interaction.followup.send(
            f"🏦 **{금액:,}** {CURRENCY} 예치 완료! 예치금 **{new_balance:,}** · 지갑 {remaining:,}", ephemeral=True
        )

    @bank_group.command(name="출금", description="예치금을 지갑으로 출금합니다.")
    @app_commands.describe(금액="출금할 포인트")
    @app_commands.guild_only()
    async def withdraw(self, interaction: discord.Interaction, 금액: int):
        if not interaction.guild:
            return
        if 금액 <= 0:
            await interaction.response.send_message("1 이상을 입력해 주세요.", ephemeral=True)
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        await interaction.response.defer(ephemeral=True)
        balance, _ = await asyncio.to_thread(_accrue, g, u)
        if 금액 > balance:
            await interaction.followup.send(
                f"예치금이 부족해요. (예치금 {balance:,} {CURRENCY})", ephemeral=True
            )
            return
        new_balance = balance - 금액
        await asyncio.to_thread(_set_account, g, u, new_balance, _utcnow().isoformat())
        wallet = await asyncio.to_thread(add_user_points, g, u, 금액)
        await interaction.followup.send(
            f"🏦 **{금액:,}** {CURRENCY} 출금 완료! 예치금 **{new_balance:,}** · 지갑 {wallet:,}", ephemeral=True
        )


def _wallet(g: str, u: str) -> int:
    from .db_repo import get_user_points
    return get_user_points(g, u)


async def setup(bot: commands.Bot):
    await bot.add_cog(Bank(bot))
