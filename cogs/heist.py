from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from .db_repo import add_user_points, deduct_user_points, get_user_points

HEIST_RECRUIT_SECONDS = 300  # 5분
HEIST_MIN_BET = 1000
HEIST_MAX_BET = 100_000

KST = timezone(timedelta(hours=9))


def _success_rate(num_participants: int) -> float:
    return min(0.20 + 0.10 * (num_participants - 1), 0.80)


def _payout_multiplier(num_participants: int) -> float:
    table = {1: 1.5, 2: 2.0, 3: 2.5, 4: 3.0}
    return table.get(num_participants, 3.0)


class HeistJoinView(discord.ui.View):
    def __init__(self, cog: "Heist", guild_id: int, bet: int):
        super().__init__(timeout=HEIST_RECRUIT_SECONDS)
        self.cog = cog
        self.guild_id = guild_id
        self.bet = bet
        self.message: discord.Message | None = None

    @discord.ui.button(label="강도 참여!", emoji="🦹", style=discord.ButtonStyle.danger)
    async def join_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return

        heist = self.cog._active_heists.get(self.guild_id)
        if not heist:
            await interaction.response.send_message("이미 끝난 강도입니다.", ephemeral=True)
            return

        user_id = str(interaction.user.id)
        if user_id in heist["participants"]:
            await interaction.response.send_message("이미 참여 중입니다!", ephemeral=True)
            return

        await interaction.response.defer()

        ok, remaining = await asyncio.to_thread(
            deduct_user_points, str(self.guild_id), user_id, self.bet
        )
        if not ok:
            await interaction.followup.send(
                f"포인트가 부족합니다! 현재 **{remaining:,}** 포인트 (필요: **{self.bet:,}** 포인트)",
                ephemeral=True,
            )
            return

        heist["participants"][user_id] = interaction.user.display_name
        await interaction.followup.send(
            f"🦹 **{interaction.user.display_name}** 님이 강도에 참여했습니다! ({self.bet:,} 포인트 베팅)",
            ephemeral=False,
        )
        await self._refresh_embed(heist)

    async def _refresh_embed(self, heist: dict):
        if not self.message:
            return
        embed = _build_recruit_embed(heist)
        try:
            await self.message.edit(embed=embed, view=self)
        except Exception:
            pass

    async def on_timeout(self):
        heist = self.cog._active_heists.get(self.guild_id)
        if heist and not heist.get("resolved"):
            await self.cog._resolve_heist(self.guild_id)


def _build_recruit_embed(heist: dict) -> discord.Embed:
    participants = heist["participants"]
    bet = heist["bet"]
    ends_at = heist["ends_at"]
    num = len(participants)
    rate = _success_rate(num)
    mult = _payout_multiplier(num)

    embed = discord.Embed(
        title="🦹 서버 강도 모집 중!",
        description=(
            f"**베팅 금액**: {bet:,} 포인트\n"
            f"**성공 시 배당**: {mult:.1f}× (1인당 **{int(bet * mult):,}** 포인트)\n"
            f"**현재 성공률**: {int(rate * 100)}%\n"
            f"**종료**: <t:{int(ends_at.timestamp())}:R>"
        ),
        color=0xE74C3C,
    )
    names = "\n".join(f"• {n}" for n in participants.values()) or "없음"
    embed.add_field(name=f"참가자 ({num}명)", value=names, inline=False)
    embed.add_field(
        name="📜 규칙",
        value=(
            "• 모집 5분 동안 **[강도 참여!]** 버튼으로 참가 (같은 금액 베팅)\n"
            "• 인원이 많을수록 **성공률↑·배당↑** (성공률 최대 80%)\n"
            "• 성공: 베팅 × 배당 획득 / 실패: 베팅 **전액 몰수**"
        ),
        inline=False,
    )
    embed.set_footer(text="강도 참여! 버튼을 눌러 참가하세요")
    return embed


class Heist(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._active_heists: dict[int, dict] = {}

    heist_group = app_commands.Group(name="강도", description="서버 강도 게임")

    @heist_group.command(name="시작", description="서버 강도를 시작합니다. (최소 1,000 포인트)")
    @app_commands.describe(금액="베팅할 포인트 (1,000 ~ 100,000)")
    @app_commands.guild_only()
    async def start_heist(self, interaction: discord.Interaction, 금액: int):
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return

        # 강도 시작은 관리자만 (현황은 누구나 가능)
        if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("강도 시작은 관리자만 사용할 수 있습니다.", ephemeral=True)
            return

        guild_id = interaction.guild.id
        if guild_id in self._active_heists:
            await interaction.response.send_message("현재 진행 중인 강도가 있습니다! 끝난 후 다시 시도하세요.", ephemeral=True)
            return

        if not (HEIST_MIN_BET <= 금액 <= HEIST_MAX_BET):
            await interaction.response.send_message(
                f"베팅 금액은 **{HEIST_MIN_BET:,}** ~ **{HEIST_MAX_BET:,}** 포인트 사이여야 합니다.",
                ephemeral=True,
            )
            return

        user_id = str(interaction.user.id)
        ok, remaining = await asyncio.to_thread(deduct_user_points, str(guild_id), user_id, 금액)
        if not ok:
            await interaction.response.send_message(
                f"포인트가 부족합니다! 현재 **{remaining:,}** 포인트 (필요: **{금액:,}** 포인트)",
                ephemeral=True,
            )
            return

        ends_at = datetime.now(KST) + timedelta(seconds=HEIST_RECRUIT_SECONDS)
        heist: dict = {
            "initiator_id": user_id,
            "bet": 금액,
            "participants": {user_id: interaction.user.display_name},
            "ends_at": ends_at,
            "resolved": False,
            "channel_id": interaction.channel_id,
        }
        self._active_heists[guild_id] = heist

        view = HeistJoinView(self, guild_id, 금액)
        embed = _build_recruit_embed(heist)

        await interaction.response.send_message(
            f"🦹 **{interaction.user.display_name}** 님이 서버 강도를 시작했습니다!", embed=embed, view=view
        )
        msg = await interaction.original_response()
        view.message = msg

        asyncio.get_running_loop().call_later(HEIST_RECRUIT_SECONDS, lambda: asyncio.ensure_future(self._resolve_heist(guild_id)))

    async def _resolve_heist(self, guild_id: int):
        heist = self._active_heists.pop(guild_id, None)
        if not heist or heist.get("resolved"):
            return
        heist["resolved"] = True

        participants = heist["participants"]
        bet = heist["bet"]
        num = len(participants)
        rate = _success_rate(num)
        success = random.random() < rate

        channel = self.bot.get_channel(heist["channel_id"])
        if not isinstance(channel, discord.TextChannel):
            return

        if success:
            mult = _payout_multiplier(num)
            payout = int(bet * mult)
            for uid in participants:
                await asyncio.to_thread(add_user_points, str(guild_id), uid, payout)

            dq = self.bot.get_cog("DailyQuest")

            names = ", ".join(f"**{n}**" for n in participants.values())
            embed = discord.Embed(
                title="🎉 강도 성공!",
                description=(
                    f"작전이 완벽하게 성공했습니다!\n\n"
                    f"참가자: {names}\n"
                    f"1인당 획득: **{payout:,}** 포인트 ({mult:.1f}×)"
                ),
                color=0x2ECC71,
            )
            embed.add_field(name="참가자 수", value=f"{num}명", inline=True)
            embed.add_field(name="성공률", value=f"{int(rate * 100)}%", inline=True)
            await channel.send(embed=embed)

            if dq:
                for uid in participants:
                    try:
                        member = channel.guild.get_member(int(uid))
                        if member:
                            await dq.record_action(guild_id, int(uid), "heist_join")  # type: ignore[attr-defined]
                    except Exception:
                        pass
        else:
            story = random.choice([
                "경보가 울렸습니다! 경비원이 달려왔습니다. 전원 도망치느라 포인트를 모두 잃었습니다! 🚨",
                "금고 비밀번호가 틀렸습니다. 잡혀서 포인트를 몰수당했습니다! 🔒",
                "내부 제보자가 있었습니다. 매복에 걸려 포인트를 압수당했습니다! 🕵️",
                "탈출 차량이 고장났습니다. 현장에서 검거되어 전 재산을 잃었습니다! 🚗💥",
            ])
            names = ", ".join(f"**{n}**" for n in participants.values())
            embed = discord.Embed(
                title="🚨 강도 실패!",
                description=f"{story}\n\n참가자: {names}\n잃은 포인트: **{bet:,}** 포인트씩",
                color=0xE74C3C,
            )
            embed.add_field(name="참가자 수", value=f"{num}명", inline=True)
            embed.add_field(name="성공률", value=f"{int(rate * 100)}%였는데...", inline=True)
            await channel.send(embed=embed)

    @heist_group.command(name="현황", description="현재 진행 중인 강도 현황을 확인합니다.")
    @app_commands.guild_only()
    async def heist_status(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        heist = self._active_heists.get(interaction.guild.id)
        if not heist:
            await interaction.response.send_message("현재 진행 중인 강도가 없습니다.", ephemeral=True)
            return
        await interaction.response.send_message(embed=_build_recruit_embed(heist), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Heist(bot))
