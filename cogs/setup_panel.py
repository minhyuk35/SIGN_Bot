# -*- coding: utf-8 -*-
import discord
from discord import app_commands
from discord.ext import commands


class SetupPanel(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command(name="서버설정")
    @commands.has_permissions(administrator=True)
    async def server_settings(self, ctx: commands.Context):
        await ctx.send("서버 설정 패널은 하드코딩 모드에서 사용하지 않습니다. `cogs/hardcoded_config.py`를 수정해 주세요.")

    @app_commands.command(name="서버설정", description="하드코딩 설정 안내")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def server_settings_slash(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            "서버 설정 패널은 하드코딩 모드에서 사용하지 않습니다. `cogs/hardcoded_config.py`를 수정해 주세요.",
            ephemeral=True,
        )


async def setup(bot):
    await bot.add_cog(SetupPanel(bot))
