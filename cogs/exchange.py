from __future__ import annotations

import asyncio

import discord
from discord import app_commands
from discord.ext import commands

from . import site_db
from .db_repo import add_user_points, deduct_user_points

CONVERT_RATE = 100  # 디코 100p = 사이트 1p (사이트 api/discord-points 와 동일하게 유지)


class Exchange(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="환전",
        description="디스코드 포인트를 사이트(ASTRA) 포인트로 환전합니다. (100 디코 = 1 ASTRA)",
    )
    @app_commands.describe(디스코드포인트=f"환전할 디스코드 포인트 (최소 {CONVERT_RATE}, {CONVERT_RATE}단위)")
    @app_commands.guild_only()
    async def exchange(self, interaction: discord.Interaction, 디스코드포인트: int):
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if 디스코드포인트 < CONVERT_RATE:
            await interaction.response.send_message(
                f"최소 **{CONVERT_RATE}** 디스코드 포인트부터 환전할 수 있습니다.", ephemeral=True
            )
            return

        astra = 디스코드포인트 // CONVERT_RATE
        spend = astra * CONVERT_RATE  # 100단위만 환전(나머지는 차감하지 않음)

        await interaction.response.defer(ephemeral=True)

        if not site_db.site_db_available():
            await interaction.followup.send(
                "사이트 연동 설정이 되어 있지 않습니다. 관리자에게 문의하세요.", ephemeral=True
            )
            return

        site_user_id = await asyncio.to_thread(site_db.get_site_user_id, str(interaction.user.id))
        if not site_user_id:
            await interaction.followup.send(
                "사이트와 디스코드가 연동되어 있지 않습니다. 사이트에서 **디스코드로 로그인/연동** 후 다시 시도해 주세요.",
                ephemeral=True,
            )
            return

        # 1) 디코 포인트 차감
        ok, remaining = await asyncio.to_thread(
            deduct_user_points, str(interaction.guild.id), str(interaction.user.id), spend
        )
        if not ok:
            await interaction.followup.send(
                f"포인트가 부족합니다. 현재 **{remaining:,}** P (필요 **{spend:,}** P)", ephemeral=True
            )
            return

        # 2) 사이트 포인트 지급 (실패 시 디코 환불)
        added = await asyncio.to_thread(site_db.add_site_points, site_user_id, astra)
        if not added:
            await asyncio.to_thread(
                add_user_points, str(interaction.guild.id), str(interaction.user.id), spend
            )
            await interaction.followup.send(
                "사이트 포인트 지급에 실패해 환전을 취소했습니다(디코 포인트 환불). 잠시 후 다시 시도해 주세요.",
                ephemeral=True,
            )
            return

        # 환전상 배지 부여(사이트, 멱등)
        await asyncio.to_thread(site_db.add_site_badge, site_user_id, "exchanger")

        embed = discord.Embed(title="💱 환전 완료", color=0x22D3EE)
        embed.add_field(name="사용", value=f"**{spend:,}** 디코 P", inline=True)
        embed.add_field(name="획득", value=f"**{astra:,}** ASTRA P", inline=True)
        embed.add_field(name="남은 디코 P", value=f"**{remaining:,}** P", inline=True)
        embed.set_footer(text="환전율 100 : 1 · 사이트 머니랩에서 확인하세요")
        await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Exchange(bot))
