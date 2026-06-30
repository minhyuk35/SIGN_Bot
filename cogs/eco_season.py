from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from . import eco_db, hardcoded_config as cfg
from .db_repo import add_user_points
from .eco_data import current_season

KST = timezone(timedelta(hours=9))
SEASON_REWARDS = [10000, 5000, 3000]  # 1~3위
ANNOUNCE_CHANNEL_ID = int(cfg.MAIN_CHAT_CHANNEL_ID) if str(getattr(cfg, "MAIN_CHAT_CHANNEL_ID", "")).isdigit() else 0


def _prev_season() -> str:
    now = datetime.now(KST)
    first = now.replace(day=1)
    prev = first - timedelta(days=1)
    return prev.strftime("%Y-%m")


class EcoSeason(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        self.season_rollover.start()

    def cog_unload(self):
        self.season_rollover.cancel()

    @app_commands.command(name="시즌", description="이번 시즌 생태계 활동 랭킹을 봅니다.")
    @app_commands.guild_only()
    async def season(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g = str(interaction.guild.id)
        season = current_season()
        top = await self.bot.loop.run_in_executor(None, eco_db.get_season_top, g, season, 10)
        embed = discord.Embed(title=f"🏆 시즌 랭킹 · {season}", color=0xFBBF24,
                              description="포획 +1 · 수확 +3 · 배틀승 +5 · 제작 +2 · 월말 상위 3명 보상")
        if not top:
            embed.add_field(name="랭킹", value="아직 점수가 없어요. 활동해서 1위를 노려보세요!", inline=False)
        else:
            medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 7
            lines = [f"{medals[i]} <@{uid}> — **{score:,}**점" for i, (uid, score) in enumerate(top)]
            embed.add_field(name="TOP 10", value="\n".join(lines), inline=False)
        embed.set_footer(text="ASTRA · 생태계 시즌")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ── 월말 자동 정산 ──────────────────────────────────────────────────────────
    @tasks.loop(minutes=60)
    async def season_rollover(self):
        prev = _prev_season()
        for guild in self.bot.guilds:
            g = str(guild.id)
            try:
                if await self.bot.loop.run_in_executor(None, eco_db.is_season_settled, g, prev):
                    continue
                top = await self.bot.loop.run_in_executor(None, eco_db.get_season_top, g, prev, 3)
                if not top:
                    # 점수가 전혀 없으면 정산 마커만 남기고 종료(다음 달 중복 방지)
                    await self.bot.loop.run_in_executor(None, eco_db.mark_season_settled, g, prev)
                    continue
                lines = []
                for i, (uid, score) in enumerate(top):
                    reward = SEASON_REWARDS[i] if i < len(SEASON_REWARDS) else 0
                    if reward:
                        await self.bot.loop.run_in_executor(None, add_user_points, g, uid, reward)
                    medal = ["🥇", "🥈", "🥉"][i] if i < 3 else "🔹"
                    lines.append(f"{medal} <@{uid}> — {score:,}점 · +**{reward:,}** P")
                await self.bot.loop.run_in_executor(None, eco_db.mark_season_settled, g, prev)
                channel = self.bot.get_channel(ANNOUNCE_CHANNEL_ID) if ANNOUNCE_CHANNEL_ID else None
                if isinstance(channel, discord.TextChannel):
                    embed = discord.Embed(title=f"🏆 {prev} 시즌 종료!", description="\n".join(lines), color=0xFBBF24)
                    embed.set_footer(text="새 시즌이 시작됐어요. 다시 1위를 노려보세요!")
                    try:
                        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions(users=True))
                    except discord.HTTPException:
                        pass
            except Exception as e:  # noqa: BLE001
                print(f"[EcoSeason] 정산 오류: {e}")

    @season_rollover.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(EcoSeason(bot))
