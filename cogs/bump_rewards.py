from __future__ import annotations

import asyncio

import discord
from discord.ext import commands

from .db_repo import credit_points_once

# 서버 홍보(부스트/갱신) 명령어를 쓰면 자동으로 포인트를 지급한다.
# 각 항목: 어느 채널에서, 어떤 슬래시 명령어를 썼을 때, 성공 메시지에 어떤 문구가 들어가야 지급할지.
BUMP_SOURCES: list[dict] = [
    {
        "key": "disboard_bump",
        "label": "DISBOARD `/bump`",
        "channel_id": 1301511404754436147,
        "command_name": "bump",
        "success_keywords": ("갱신 완료", "bump done"),
        "reward": 3000,
    },
    {
        "key": "dicoall_up",
        "label": "Dicoall `/up`",
        "channel_id": 1318241230408388751,
        "command_name": "up",
        "success_keywords": ("갱신되었습니다", "정상적으로 노출"),
        "reward": 3000,
    },
]


def _message_text(message: discord.Message) -> str:
    parts = [message.content or ""]
    for embed in message.embeds:
        if embed.title:
            parts.append(embed.title)
        if embed.description:
            parts.append(embed.description)
        for field in embed.fields:
            if field.name:
                parts.append(field.name)
            if field.value:
                parts.append(field.value)
    return " ".join(parts)


class BumpRewards(commands.Cog):
    """다른 봇의 서버 홍보 명령어(/bump, /up 등) 사용을 감지해 포인트를 자동 지급한다."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild or not message.author.bot:
            return

        source = next((s for s in BUMP_SOURCES if s["channel_id"] == message.channel.id), None)
        if source is None:
            return

        # message.interaction: 이 메시지가 어떤 슬래시 명령어의 응답인지(명령어 이름 + 사용자) 알려준다.
        interaction = message.interaction
        if interaction is None or interaction.name != source["command_name"]:
            return

        text = _message_text(message).lower()
        if not any(keyword.lower() in text for keyword in source["success_keywords"]):
            return

        user = interaction.user
        reward = int(source["reward"])
        settlement_id = f"{source['key']}:{message.id}"

        awarded = await asyncio.to_thread(
            credit_points_once, str(message.guild.id), str(user.id), reward, settlement_id
        )
        if not awarded:
            return

        try:
            await message.channel.send(
                f"🔼 {user.mention}님, {source['label']} 사용 감사합니다! **{reward:,}P** 지급되었습니다."
            )
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(BumpRewards(bot))
