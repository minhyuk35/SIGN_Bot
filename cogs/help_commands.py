from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

# 안내 채널
COMMANDS_CHANNEL_ID = 1517028302286749748        # 명령어 모음 채널
SUGGEST_PRIVATE_CHANNEL_ID = 1303770001047683204  # 비공개 건의/신고
SUGGEST_PUBLIC_CHANNEL_ID = 1303769562201854054   # 공개 건의


def mafia_help_embed() -> discord.Embed:
    embed = discord.Embed(title="🎭 ASTRA 마피아 — 도움말", color=0x9B59B6)
    embed.add_field(
        name="🎮 진행 순서",
        value=(
            "[🏠 방 생성] → 베팅 입력 → 전용 채널 생성\n"
            "다른 사람들이 [🎭 참가] 로 합류\n"
            "방장이 DM의 [▶️ 게임 시작] 을 누르면 시작\n"
            "직업을 DM으로 받고 채널에서 게임 진행\n"
            "최소 5명 · 최대 10명"
        ),
        inline=False,
    )
    embed.add_field(
        name="👥 직업",
        value=(
            "🔪 마피아 — 밤마다 시민 제거\n"
            "🩺 의사 — 밤마다 한 명 보호\n"
            "🔍 경찰 — 밤마다 한 명 조사\n"
            "🪖 군인 — 마피아 공격 1회 방어\n"
            "🔮 영매 — 사망자 직업 파악\n"
            "📰 기자 — 1회 직업 전체 공개\n"
            "🗳️ 정치인 — 투표 2표\n"
            "🕴️ 스파이 — 마피아 편, 시민으로 위장\n"
            "💋 마담 — 밤에 능력 봉쇄\n"
            "🤡 광대 — 처형당하면 단독 승리"
        ),
        inline=False,
    )
    embed.add_field(
        name="🏆 승리 조건",
        value=(
            "🛡️ 마피아 전멸 → 시민 승리\n"
            "🔪 마피아 수 ≥ 시민 수 → 마피아 승리\n"
            "🤡 광대가 처형 → 광대 단독 승리"
        ),
        inline=False,
    )
    embed.add_field(
        name="💰 베팅",
        value="100 ~ 50,000 P / 명\n승리 진영이 팟 전체를 균등 분배",
        inline=False,
    )
    embed.set_footer(text="ASTRA · 마피아")
    return embed


class HelpCommands(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="마피아도움말", description="마피아 게임의 진행 순서·직업·승리 조건을 봅니다.")
    @app_commands.guild_only()
    async def mafia_help(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=mafia_help_embed(), ephemeral=True)

    @app_commands.command(name="도움말", description="명령어 모음·문의 채널·마피아 규칙을 안내합니다.")
    @app_commands.guild_only()
    async def help_cmd(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="📖 ASTRA 도움말",
            color=0x22D3EE,
            description=(
                f"📚 전체 명령어 모음 → <#{COMMANDS_CHANNEL_ID}>\n"
                f"🎭 마피아 규칙 → `/마피아도움말`\n\n"
                f"🔒 비공개 건의·신고 → <#{SUGGEST_PRIVATE_CHANNEL_ID}>\n"
                f"📢 공개 건의 → <#{SUGGEST_PUBLIC_CHANNEL_ID}>\n\n"
                "💬 봇에게 **DM**으로 질문하면 AI가 명령어와 팁을 알려드려요!"
            ),
        )
        embed.set_footer(text="ASTRA")
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(HelpCommands(bot))
