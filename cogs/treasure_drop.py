from __future__ import annotations

import asyncio
import random

import discord
from discord import app_commands
from discord.ext import commands

from .db_repo import add_user_points

TREASURE_DROP_CHANNEL_ID = 1318226180230480012
DROP_TRIGGER_MIN = 50
DROP_TRIGGER_MAX = 100
DROP_EXPIRY_SECONDS = 60

GRADES: dict[str, dict] = {
    "일반":  {"points": 500,  "color": 0xA8A8A8, "emoji": "📦", "weight": 70},
    "희귀":  {"points": 2000, "color": 0x5865F2, "emoji": "💎", "weight": 25},
    "전설":  {"points": 5000, "color": 0xFFD700, "emoji": "⭐", "weight": 5},
}

_GRADE_KEYS   = list(GRADES.keys())
_GRADE_WEIGHTS = [GRADES[g]["weight"] for g in _GRADE_KEYS]


def _pick_grade() -> str:
    return random.choices(_GRADE_KEYS, weights=_GRADE_WEIGHTS)[0]


class ClaimView(discord.ui.View):
    def __init__(self, cog: "TreasureDrop", guild_id: int, grade: str, points: int):
        super().__init__(timeout=DROP_EXPIRY_SECONDS)
        self.cog = cog
        self.guild_id = guild_id
        self.grade = grade
        self.points = points
        self.message: discord.Message | None = None

    @discord.ui.button(label="잡아!", emoji="🤲", style=discord.ButtonStyle.success)
    async def claim_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        await self.cog.process_claim(interaction, interaction.user, self.guild_id)

    async def on_timeout(self):
        self.cog._active_drops.pop(self.guild_id, None)
        if self.message:
            try:
                embed = discord.Embed(
                    title="📭 유물 회수됨",
                    description="아무도 잡지 못해 유물이 우주 저편으로 사라졌습니다...",
                    color=0x555555,
                )
                await self.message.edit(embed=embed, view=None)
            except Exception:
                pass
            

class TreasureDrop(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._msg_counts: dict[int, int] = {}
        self._thresholds: dict[int, int] = {}
        self._active_drops: dict[int, dict] = {}

    def _threshold(self, guild_id: int) -> int:
        if guild_id not in self._thresholds:
            self._thresholds[guild_id] = random.randint(DROP_TRIGGER_MIN, DROP_TRIGGER_MAX)
        return self._thresholds[guild_id]

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        if message.channel.id != TREASURE_DROP_CHANNEL_ID:
            return
        guild_id = message.guild.id
        if guild_id in self._active_drops:
            return

        self._msg_counts[guild_id] = self._msg_counts.get(guild_id, 0) + 1
        if self._msg_counts[guild_id] >= self._threshold(guild_id):
            self._msg_counts[guild_id] = 0
            self._thresholds[guild_id] = random.randint(DROP_TRIGGER_MIN, DROP_TRIGGER_MAX)
            if isinstance(message.channel, discord.TextChannel):
                await self._spawn_drop(message.channel, guild_id)

    async def _spawn_drop(self, channel: discord.TextChannel, guild_id: int):
        grade = _pick_grade()
        info = GRADES[grade]
        points = info["points"]

        view = ClaimView(self, guild_id, grade, points)
        embed = discord.Embed(
            title=f"{info['emoji']} 우주 유물 발견!",
            description=(
                f"**{grade}** 등급 유물이 나타났습니다!\n"
                f"**잡아!** 버튼 또는 `/잡아` 명령어로 먼저 획득하세요."
            ),
            color=info["color"],
        )
        embed.add_field(name="보상", value=f"**{points:,}** 포인트", inline=True)
        embed.add_field(name="등급", value=f"{info['emoji']} {grade}", inline=True)
        embed.set_footer(text=f"⏳ {DROP_EXPIRY_SECONDS}초 안에 잡지 않으면 사라집니다!")

        msg = await channel.send(embed=embed, view=view)
        view.message = msg
        self._active_drops[guild_id] = {"message": msg, "grade": grade, "points": points, "view": view, "claimed": False}

    async def process_claim(
        self,
        interaction: discord.Interaction,
        user: discord.User | discord.Member,
        guild_id: int,
    ):
        drop = self._active_drops.get(guild_id)
        if not drop or drop["claimed"]:
            if not interaction.response.is_done():
                await interaction.response.send_message("이미 누군가가 잡았거나 유물이 사라졌습니다!", ephemeral=True)
            return

        drop["claimed"] = True
        self._active_drops.pop(guild_id, None)
        view: ClaimView = drop["view"]
        view.stop()

        grade = drop["grade"]
        points = drop["points"]
        info = GRADES[grade]

        if not interaction.response.is_done():
            await interaction.response.defer()

        await asyncio.to_thread(add_user_points, str(guild_id), str(user.id), points)

        dq = self.bot.get_cog("DailyQuest")
        if dq:
            await dq.record_action(guild_id, user.id, "treasure_grab")  # type: ignore[attr-defined]

        result_embed = discord.Embed(
            title=f"{info['emoji']} 유물 획득!",
            description=f"**{user.display_name}** 님이 **{grade}** 유물을 잡았습니다!",
            color=info["color"],
        )
        result_embed.add_field(name="획득 포인트", value=f"**{points:,}** 포인트", inline=True)
        result_embed.set_author(name=user.display_name, icon_url=user.display_avatar.url)

        msg: discord.Message | None = drop.get("message")
        if msg:
            try:
                await msg.edit(embed=result_embed, view=None)
            except Exception:
                pass

        try:
            await interaction.followup.send(
                f"{info['emoji']} **{user.display_name}** 님이 **{points:,}** 포인트를 획득했습니다!",
                ephemeral=False,
            )
        except Exception:
            pass

    @app_commands.command(name="잡아", description="채널에 출현한 우주 유물을 잡습니다!")
    @app_commands.guild_only()
    async def claim_slash(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if interaction.channel_id != TREASURE_DROP_CHANNEL_ID:
            await interaction.response.send_message(
                f"<#{TREASURE_DROP_CHANNEL_ID}> 채널에서만 사용할 수 있습니다.", ephemeral=True
            )
            return
        await self.process_claim(interaction, interaction.user, interaction.guild.id)


async def setup(bot: commands.Bot):
    await bot.add_cog(TreasureDrop(bot))
